"""Ren'Py en->uk localization pipeline. Stdlib only, Python 3.9+."""
import argparse, csv, fnmatch, hashlib, json, os, pickle, re, shutil, subprocess, sys, time
import urllib.request, urllib.error, zipfile, zlib, io
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LANG = "ukrainian"
RATE_LIMIT_WAIT = 30
_last_request = time.monotonic()


def die(msg):
    sys.exit("ПОМИЛКА: " + msg)


def load_config(path):
    path = Path(path).resolve()
    if not path.exists():
        die("немає файлу конфігурації %s" % path)
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    base = path.parent
    for key in ("game_dir", "sdk_dir", "workspace", "cache", "glossary",
                "fonts_dir", "build_dir", "unrpyc", "test_game_dir"):
        if cfg.get(key):
            p = Path(cfg[key])
            cfg[key] = p if p.is_absolute() else base / p
    return cfg


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("%s.%d.%d.tmp" % (path.name, os.getpid(), time.time_ns()))
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if attempt == 4:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
            time.sleep(0.2)


def read_text(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return f.read()


def tl_dir(cfg):
    return cfg["workspace"] / "game" / "tl" / LANG


# ---------- 1. extraction ----------
class SafeUnpickler(pickle.Unpickler):
    """RPA index is a pickle from a third party: forbid arbitrary classes."""
    def find_class(self, module, name):
        if (module, name) == ("_codecs", "encode"):
            import codecs
            return codecs.encode
        if module in ("__builtin__", "builtins") and name == "bytes":
            return bytes
        raise pickle.UnpicklingError("заборонений об'єкт %s.%s" % (module, name))


def extract_rpa(archive, dest):
    dest = dest.resolve()
    with open(archive, "rb") as f:
        head = f.readline().split()
        if not head or head[0] not in (b"RPA-3.0", b"RPA-2.0"):
            die("%s: невідомий формат архіву" % archive.name)
        offset = int(head[1], 16)
        key = 0
        if head[0] == b"RPA-3.0":
            for part in head[2:]:
                key ^= int(part, 16)
        f.seek(offset)
        index = SafeUnpickler(io.BytesIO(zlib.decompress(f.read())),
                              encoding="latin-1").load()
        extracted = 0
        for name, chunks in index.items():
            target = (dest / name).resolve()
            if dest not in target.parents:
                die("небезпечний шлях в архіві: %r" % name)
            parts = name.replace("\\", "/").split("/")
            if len(parts) >= 2 and tuple(part.lower() for part in parts[:2]) == ("tl", LANG):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "wb") as out:
                for chunk in chunks:
                    off, length = chunk[0] ^ key, chunk[1] ^ key
                    prefix = chunk[2] if len(chunk) > 2 else b""
                    if isinstance(prefix, str):
                        prefix = prefix.encode("latin-1")
                    out.write(prefix)
                    f.seek(off)
                    left = length - len(prefix)
                    while left > 0:
                        block = f.read(min(left, 1 << 20))
                        if not block:
                            die("пошкоджений архів %s" % archive.name)
                        out.write(block)
                        left -= len(block)
            extracted += 1
    return extracted


def sdk_python(cfg):
    exe = cfg["sdk_dir"] / "lib" / "py3-windows-x86_64" / "python.exe"
    return str(exe) if exe.exists() else sys.executable


def cmd_extract(cfg, args):
    src = cfg["game_dir"] / "game"
    ws = cfg["workspace"].resolve()
    if not src.is_dir():
        die("не знайдено %s" % src)
    game = cfg["game_dir"].resolve()
    if ws == game or game in ws.parents or ws in game.parents:
        die("workspace має бути окремо від теки гри")
    dest = ws / "game"
    marker = ws / ".extracted"
    if marker.exists() and not args.force:
        print("extract: вже зроблено (--force щоб повторити)")
        return
    dest.mkdir(parents=True, exist_ok=True)
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        if p.is_file() and p.suffix.lower() != ".rpa" and rel.parts[0] not in ("saves", "cache"):
            if rel.parts[:2] == ("tl", LANG):
                continue  # never overwrite our translations with an installed patch
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest / rel)
    for archive in sorted(src.rglob("*.rpa")):
        print("  %s: %d файлів" % (archive.name, extract_rpa(archive, dest)))
    orphans = [p for p in dest.rglob("*.rpyc")
               if "tl" not in p.relative_to(dest).parts
               and not p.with_suffix(".rpy").exists()]
    if orphans:
        tool = cfg.get("unrpyc")
        if not tool or not tool.exists():
            die("%d файлів .rpyc без .rpy: вкажіть шлях до unrpyc.py у config.json" % len(orphans))
        for i in range(0, len(orphans), 50):
            try:
                subprocess.run(
                    [sdk_python(cfg), str(tool)] + [str(p) for p in orphans[i:i + 50]],
                    check=True, stdin=subprocess.DEVNULL,
                    timeout=cfg.get("renpy_timeout", 1800),
                )
            except subprocess.TimeoutExpired:
                die("unrpyc не завершився за %s секунд" % cfg.get("renpy_timeout", 1800))
        left = [p for p in orphans if not p.with_suffix(".rpy").exists()]
        if left:
            die("unrpyc не декомпілював %d файлів, напр. %s" % (len(left), left[0]))
    write_atomic(marker, "ok\n")
    print("extract: готово")


# ---------- 2. templates ----------
def run_renpy(cfg, *args):
    launcher = cfg["sdk_dir"] / "renpy.py"
    if not launcher.exists():
        die("не знайдено %s" % launcher)
    timeout = cfg.get("renpy_timeout", 1800)
    try:
        return subprocess.run(
            [sdk_python(cfg), str(launcher), str(cfg["workspace"])] + list(args),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        die("Ren'Py command timed out after %s seconds: %s" % (timeout, " ".join(args)))


def cmd_templates(cfg, args):
    # Ren'Py only appends missing blocks, existing translations stay.
    r = run_renpy(cfg, "translate", LANG, "--empty")
    print(r.stdout.strip())
    if r.returncode or not tl_dir(cfg).is_dir():
        die("Ren'Py не згенерував шаблони")
    print("templates: %d файлів" % len(list(tl_dir(cfg).rglob("*.rpy"))))


# ---------- 3. parser and sanitizer ----------
LITERAL = re.compile(r'"((?:\\.|[^"\\])*)"')
SKIP_STATEMENTS = ("voice", "play", "stop", "queue", "scene", "show", "hide",
                   "with", "$", "pause", "nvl", "window", "#")
GENERATED = {"fonts.rpy", "init_lang.rpy", "uk_gender.rpy"}
GTAG = re.compile(r'\{ukg=[^{}\[\]\\"|]*\|[^{}\[\]\\"|]*\|[^{}\[\]\\"|]*\}')

def ukg_errors(text):
    """Return malformed {ukg=...} tags; each tag needs three non-empty forms."""
    errors = []
    for match in re.finditer(r"\{ukg=([^{}]*)\}", text):
        parts = match.group(1).split("|")
        if len(parts) != 3 or any(not part.strip() for part in parts):
            errors.append(match.group(0))
    return errors


def collapse_ukg(text):
    """Replace a valid {ukg=X|X|X} tag with its single visible form."""
    def replace(match):
        forms = [part.strip() for part in match.group(1).split("|")]
        if len(forms) == 3 and forms[0] and forms[0] == forms[1] == forms[2]:
            return forms[0]
        return match.group(0)
    return re.sub(r"\{ukg=([^{}]*)\}", replace, text)


GENDER_RPY_TEMPLATE = """init python:
    def _uk_gender_tag(tag, argument):
        forms = [part.strip() for part in argument.split("|")]
        index = %s.get(getattr(store, %s), 2)
        if index >= len(forms):
            index = len(forms) - 1
        value = forms[index] if index >= 0 else ""
        if not value:
            value = next((part for part in reversed(forms) if part), "")
        return [(renpy.TEXT_TEXT, value)]

    config.self_closing_custom_text_tags["ukg"] = _uk_gender_tag
"""


def gender_options(cfg):
    options = cfg.get("gender", {}) if cfg is not None else {}
    if not isinstance(options, dict):
        die("gender має бути об'єктом у конфігурації")
    enabled = options.get("enabled", True)
    if not isinstance(enabled, bool):
        die("gender.enabled має бути true або false")
    variable = options.get("pronoun_variable", "pronoun")
    if not isinstance(variable, str) or not variable.isidentifier():
        die("gender.pronoun_variable має бути назвою змінної Ren'Py")
    masculine = options.get("masculine_values", ["he/him"])
    feminine = options.get("feminine_values", ["she/her"])
    for key, values in (("masculine_values", masculine), ("feminine_values", feminine)):
        if not isinstance(values, list) or not all(isinstance(value, str) and value for value in values):
            die("gender.%s має бути списком непорожніх рядків" % key)
    if set(masculine).intersection(feminine):
        die("gender.masculine_values і gender.feminine_values не можуть перетинатися")
    return enabled, variable, masculine, feminine


def gender_enabled(cfg):
    return gender_options(cfg)[0]


def gender_rpy(cfg):
    enabled, variable, masculine, feminine = gender_options(cfg)
    if not enabled:
        return None
    pronoun_indexes = {value: 0 for value in masculine}
    pronoun_indexes.update({value: 1 for value in feminine})
    return GENDER_RPY_TEMPLATE % (
        json.dumps(pronoun_indexes, ensure_ascii=True),
        json.dumps(variable, ensure_ascii=True),
    )


def replaceable_tokens(cfg):
    values = cfg.get("replaceable", []) if cfg is not None else []
    if (not isinstance(values, list)
            or not all(isinstance(value, str) and value for value in values)):
        die("replaceable має бути списком непорожніх рядків")
    return set(values)


def replaceable(token, cfg=None):
    return (token[:1] == "[" and token[1:-1].split("!")[0]
            in replaceable_tokens(cfg))


def what_span(code):
    """Span of the spoken text: last string literal outside parentheses."""
    words = code.split(None, 1)
    if not words or words[0] in SKIP_STATEMENTS:
        return None
    depth, i, found = 0, 0, None
    while i < len(code):
        c = code[i]
        if c == '"':
            m = LITERAL.match(code, i)
            if not m:
                return None
            if depth == 0:
                found = m.span(1)
            i = m.end()
            continue
        if c == "#":
            break
        depth += c in "(["
        depth -= c in ")]"
        i += 1
    return found


class Item:
    def __init__(self, key, source, speaker, line, span, current):
        self.key, self.source, self.speaker = key, source, speaker
        self.line, self.span, self.current = line, span, current

    @property
    def done(self):
        return self.current not in ("", self.source)


def make_key(block, n, source):
    return "%s:%s:%s" % (block, n, hashlib.sha1(source.encode("utf-8")).hexdigest()[:12])


def parse(text):
    lines = text.splitlines(True)
    items, block, comments, count, old = [], None, [], 0, None
    for no, line in enumerate(lines):
        stripped = line.strip()
        head = re.match(r"^\s*translate\s+%s\s+(\w+)(?:\s+[^:]*)?:" % LANG, line)
        if head:
            block, comments, count, old = head.group(1), [], 0, None
            continue
        if block is None or not stripped or block in ("python", "style"):
            continue
        if block == "strings":
            if stripped.startswith(("old ", "new ")):
                m = LITERAL.search(line)
                if not m:
                    continue
                if stripped.startswith("old "):
                    old = m.group(1)
                elif old is not None:
                    items.append(Item(make_key("strings", 0, old), old, "UI",
                                      no, m.span(1), m.group(1)))
                    old = None
        elif stripped.startswith("#"):
            code = stripped[1:].strip()
            span = what_span(code)
            if span and line[:1] in " \t":
                comments.append((code[:code.rfind('"', 0, span[0])].strip(),
                                 code[span[0]:span[1]]))
        else:
            span = what_span(line)
            if span and count < len(comments):
                speaker, source = comments[count]
                items.append(Item(make_key(block, count, source), source,
                                  speaker or "narrator", no, span, line[span[0]:span[1]]))
                count += 1
    return lines, items


def translatable(source):
    plain = re.sub(r"\{[^{}]*\}|\[[^\[\]]*\]|\\.", "", source).strip()
    if not re.search(r"[A-Za-z]", plain):
        return False
    if re.fullmatch(r"\S+\.(png|jpe?g|webp|webm|ogg|opus|mp3|wav|ttf|otf|rpy)", plain, re.I):
        return False
    return not re.fullmatch(r"[A-Za-z0-9]+(_[A-Za-z0-9]+)+", plain)


TOKEN = re.compile(
    r"\{\{|\[\["                                   # literal braces
    r"|\{[^{}]*\}"                                  # text tags
    r"|\[(?:[^\[\]]|\[[^\[\]]*\])*\]"               # interpolation
    r"|[\]}]"                                       # unmatched literal closers
    r"|\\[^\"']"                                    # \n \\ \% \{ etc.
    r"|%\([^)]*\)[-#0 +]*[\d.]*[a-zA-Z]|%[sd]|%[aAbB]")  # printf and strftime


def protect(source):
    tokens = []

    def sub(m):
        t = m.group(0)
        kind = "VAR" if t[0] == "[" and t != "[[" else "TAG"
        tokens.append(("[[%s_%d]]" % (kind, len(tokens)), t))
        return tokens[-1][0]
    masked = TOKEN.sub(sub, source)
    return masked.replace('\\"', '"').replace("\\'", "'"), tokens


def tags_nest(text):
    stack = []
    for tag in re.findall(r"(?<!\{)\{(/?[a-z_]+)(?:=[^{}]*)?\}", text):
        if tag.startswith("/"):
            if not stack or stack.pop() != tag[1:]:
                return False
        elif tag in ("b", "i", "u", "s", "color", "size", "font", "a", "cps", "alpha", "outlinecolor", "k", "rt", "rb"):
            stack.append(tag)
    return True


GENDER_WORD = re.compile(r"^[а-яіїєґ'’]+(?:в|вся|ла|лася|ли|лися)$", re.IGNORECASE)
GENDER_WORDS = {"міг","могла","ліг","лягла","ніс","несла","вів","вела","ріс","росла","сів","сіла","радий","рада","готовий","готова","змушений","змушена","впевнений","впевнена","сам","сама","один","одна","винен","винна","правий","права","живий","жива"}
GENDER_STOP = {"він","вона","воно","вони","я","ми","ви"}
GENDER_SKIP = {"знов", "ніколи", "інколи"}


def untagged_gender(text):
    """Повернути перше родове слово про гравця поза {ukg=...} або None."""
    plain = re.sub(r"\{[^{}]*\}", " ", text)
    tokens = plain.split()
    for i, token in enumerate(tokens):
        cand = token.strip(".,;:!?—–()«»\"'’…")
        if cand.lower() != "ти":
            continue
        for raw in tokens[i + 1:i + 4]:
            cand = raw.strip(".,;:!?—–()«»\"'’…")
            if not cand:
                break
            low = cand.lower()
            if low in GENDER_SKIP:
                continue
            if low in GENDER_STOP:
                break
            if GENDER_WORD.match(low) or low in GENDER_WORDS:
                return cand
            if raw.endswith((".", "!", "?", ";", ":")):
                break
    return None

SLASH_PART = re.compile(r"^[а-яіїєґ]+$", re.IGNORECASE)


def slash_gender(text):
    """Return a slash-separated gender alternative about the player, or None."""
    plain = re.sub(r"\{[^{}]*\}", " ", text)
    tokens = plain.split()
    strip_chars = ".,;:!?—–()«»\"'’…"
    for i, raw in enumerate(tokens):
        cand = raw.strip(strip_chars)
        if cand.count("/") != 1:
            continue
        parts = cand.split("/")
        if not all(SLASH_PART.match(part) for part in parts):
            continue
        near_player = False
        for previous in reversed(tokens[max(0, i - 3):i]):
            if previous.endswith((".", "!", "?", "…", ";", ":")):
                break
            if previous.strip(strip_chars).lower() == "ти":
                near_player = True
                break
        if near_player or any(
                GENDER_WORD.match(part) or part.lower() in GENDER_WORDS for part in parts):
            return cand
    return None


FORMAL_PLAYER = re.compile(
    r"(?<!\w)(?:ви|вас|вам|вами|ваш\w*)(?!\w)", re.IGNORECASE)
VAR_PLACEHOLDER = re.compile(r"\[(?:[^\[\]]|\[[^\[\]]*\])*\]")
FORMAL_PLURAL = re.compile(
    r"\b(?:(?:two|three|four|five)(?:\s+\w+)*\s+people|"
    r"you\s+(?:and\s+\w+|two|three|four|five|both|all|guys|kids|children|people)|"
    r"\w+\s+and\s+you|of\s+you|yourselves|"
    r"your\s+(?:group|family|parents|friends|class|team|folks))\b",
    re.IGNORECASE)
FORMAL_YOU = re.compile(r"\byou(?:r|rs|rself|rselves)?\b", re.IGNORECASE)


def player_formal(text, source, speaker):
    """Return the first formal/plural «ви»-word addressed to the player, or None."""
    if not speaker or speaker.casefold() != "narrator":
        return None
    folded_source = VAR_PLACEHOLDER.sub("var", source.casefold())
    if not FORMAL_YOU.search(folded_source) or FORMAL_PLURAL.search(folded_source):
        return None
    plain = re.sub(r"\{[^{}]*\}", " ", text)
    match = FORMAL_PLAYER.search(plain.casefold())
    return match.group(0) if match else None


COND = re.compile(r"\{/?(?:if|elif|else)\b[^{}]*\}")
GLUED = re.compile(r"[^\W\d_](?:\{/?(?:if|elif|else)\b[^{}]*\})+(?=[^\W\d_])")
COND_BRANCH = re.compile(
    r"\{(?:if|elif|else)(?:=[^{}]*)?\}(?P<body>[^{}]*?)"
    r"(?=\{(?:/?(?:if|elif|else))(?:=[^{}]*)?\})")
STRAY_BRANCH = re.compile(r"(?:a|an|the|а|о)", re.IGNORECASE)


def stray_branch(text):
    """Return an article/one-letter conditional branch, or None."""
    for match in COND_BRANCH.finditer(text):
        branch = match.group("body")
        if STRAY_BRANCH.fullmatch(branch):
            return branch
    return None


def restore(translated, source, tokens, cfg=None, speaker=None):
    """Return escaped Ren'Py text, or raise ValueError."""
    if not translated.strip():
        raise ValueError("порожній переклад")
    text = translated.replace("\r", "").replace("\n", " ")
    if not gender_enabled(cfg) and re.search(r"\{ukg=", text):
        raise ValueError("{ukg=...} не можна використовувати, коли gender.enabled=false")
    if gender_enabled(cfg) and ukg_errors(text):
        raise ValueError("некоректний {ukg=...} (треба 3 непорожні форми)")
    if gender_enabled(cfg):
        text = collapse_ukg(text)
    # A model may copy a runtime variable literally instead of its placeholder.
    # Demask only an unambiguous VAR literal, then run the existing validation.
    for ph, original in tokens:
        if (original[:1] == "[" and original != "[[" and text.count(ph) == 0
                and text.count(original) == 1):
            text = text.replace(original, ph)
    for ph, original in tokens:
        if text.count(ph) != 1 and not (replaceable(original, cfg) and ph not in text):
            raise ValueError("втрачено або продубльовано %s" % ph)
    rest = GTAG.sub("", text)
    for ph, _ in tokens:
        rest = rest.replace(ph, "")
    if re.search(r"[\[\]{}\\]", rest):
        raise ValueError("зайві дужки або зворотна коса риска")
    text = text.replace('"', '\\"')
    for ph, original in tokens:
        text = text.replace(ph, original)
    if COND.findall(text) != COND.findall(source):
        raise ValueError("змінено порядок умовних тегів")
    if len(GLUED.findall(text)) > len(GLUED.findall(source)):
        raise ValueError("злиплися слова біля умовного тегу")
    if tags_nest(source) and not tags_nest(text):
        raise ValueError("порушено вкладеність тегів")
    stray = stray_branch(text)
    if stray is not None:
        raise ValueError("зайвий артикль/літера в гілці: %s" % stray)
    if gender_enabled(cfg):
        slashed = slash_gender(text)
        if slashed:
            raise ValueError("родова форма через слеш «%s» замість {ukg=...}" % slashed)
        formal = player_formal(text, source, speaker)
        if formal:
            raise ValueError("звертання «%s» до гравця замість «ти»" % formal)
        leaked = untagged_gender(text)
        if leaked:
            raise ValueError("родова форма «%s» без {ukg=...}" % leaked)
    return text


# ---------- 4. translation ----------
def load_cache(path):
    cache = {}
    if path.exists():
        for raw_line in path.read_bytes().splitlines():
            try:
                row = json.loads(raw_line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue  # invalid UTF-8 or a line cut off by a crash
            if not isinstance(row, dict):
                continue
            if all(isinstance(row.get(field), str) for field in ("fp", "key", "uk")):
                cache[(row["fp"], row["key"])] = row["uk"]
    return cache


def manual_cache_path(cfg):
    return Path(cfg["cache"]).parent / "manual.jsonl"


def load_manual(path):
    """Load key-based manual overrides; the last valid JSONL row wins."""
    manual = {}
    path = Path(path)
    if not path.exists():
        return manual
    for raw_line in path.read_bytes().splitlines():
        try:
            row = json.loads(raw_line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if (isinstance(row, dict)
                and all(isinstance(row.get(field), str) for field in ("key", "uk"))):
            manual[row["key"]] = row["uk"]
    return manual


def append_manual(path, rows):
    """Append manual overrides without rewriting existing review history."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.seek(0, os.SEEK_END)
                f.write(b"\n")
        for row in rows:
            data = {"key": row["key"], "uk": row["uk"]}
            f.write((json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())


def save_cache(path, rows, fingerprint):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.seek(0, os.SEEK_END)
                f.write(b"\n")
        for key, uk in rows:
            row = {"key": key, "uk": uk, "fp": fingerprint}
            f.write((json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())


SYSTEM = """You translate the script of a Ren'Py visual novel from English into natural, idiomatic Ukrainian.
Rules:
- Translate every item in "lines". Keep ids. "context" is for reference only, do not return it.
- Copy every [[TAG_n]] and [[VAR_n]] placeholder exactly once, placed where it belongs in the Ukrainian sentence.
- VAR placeholders are runtime values; "vars" shows their code names. Phrase sentences so grammar works for any value.
- Placeholders listed in "optional" stand for English pronouns, verbs or gendered words. Leave them out and write proper Ukrainian instead.
- "conditions" shows placeholders that switch text on and off. Every combination of branches must read as a correct sentence, with spaces and punctuation in the right places.
- Never write masculine/feminine alternatives with a slash like "йшов/йшла"; for the player use {ukg=masculine|feminine|neutral}.
- The player character is always addressed as «ти» (second person singular, informal): never «ви», «вас», «вам», «ваші». Only a child speaking politely to an unfamiliar adult may use «ви» (see glossary).
- Never dodge gendered forms by switching to «ви» or plural; for the player use {ukg=masculine|feminine|neutral}.
- For "conditions": every branch combination must read as a grammatical Ukrainian sentence. If a branch is an English article (a/an/the) or has no natural Ukrainian equivalent, leave that branch empty or restructure the sentence; never leave a stray single letter like "а" in a branch.
- Some lines include a "note" saying why the previous translation was rejected; fix that exact problem and return the full line again.
- Apart from source placeholders and Ren'Py tags, do not add square brackets, curly braces or backslashes. Use «» for quotations.
- Write natural Ukrainian without English calques or English word order; "was with his bike" → "приїхав зі своїм велосипедом", not "був із велосипедом".
- Follow Ukrainian spelling of adverbs (нерідко, поступово, щодня) and agree gender and number.
- Transliterate proper names consistently according to the Glossary.
- Follow the glossary for names, gender and ти/ви.
Answer with JSON only: {"translations": [{"id": "1", "uk": "..."}]}
Glossary:
"""

GENDER_SYSTEM = """- Use {ukg=masculine|feminine|neutral} only for words about the player character, never for other characters.
- Avoid masculine or feminine past-tense verbs, short adjectives and «сам/сама» about the player outside {ukg=...}; prefer present tense or impersonal phrasing when possible.
- All three forms must keep the same grammatical person. For the neutral form, rephrase without gender where needed.
"""


def system_prompt(cfg):
    return SYSTEM + (GENDER_SYSTEM if gender_enabled(cfg) else "")


CACHE_FORMAT = 2  # Bump when the translation payload or validation contract changes.


def cache_fingerprint(cfg, glossary):
    llm = cfg["llm"]
    inputs = {
        "format": CACHE_FORMAT,
        "system": system_prompt(cfg),
        "glossary": glossary,
        "gender": cfg.get("gender", {}),
        "replaceable": sorted(replaceable_tokens(cfg)),
        "llm": {
            "base_url": llm["base_url"].rstrip("/"),
            "model": llm["model"],
            "temperature": llm.get("temperature", 0.3),
            "json_schema": llm.get("json_schema", True),
            "extra_body": llm.get("extra_body", {}),
        },
    }
    encoded = json.dumps(inputs, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def ask_llm(cfg, glossary, payload):
    global _last_request
    llm = cfg["llm"]
    ids = [x["id"] for x in payload["lines"]]
    schema = {"type": "object", "required": ["translations"], "additionalProperties": False,
              "properties": {"translations": {
                  "type": "array", "minItems": len(ids), "maxItems": len(ids),
                  "items": {"type": "object", "required": ["id", "uk"], "additionalProperties": False,
                            "properties": {"id": {"type": "string", "enum": ids},
                                           "uk": {"type": "string"}}}}}}
    body = {"model": llm["model"], "temperature": llm.get("temperature", 0.3),
            "messages": [{"role": "system", "content": system_prompt(cfg) + glossary},
                         {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
    if llm.get("json_schema", True):
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "t", "strict": True, "schema": schema}}
    body.update(llm.get("extra_body", {}))
    key = llm.get("api_key")
    env_name = llm.get("api_key_env")
    if not key and env_name:
        key = os.environ.get(env_name, "").strip()
        if not key:
            die("немає API-ключа у змінній середовища %s" % env_name)
    if not key:
        key = "none"
    req = urllib.request.Request(llm["base_url"].rstrip("/") + "/chat/completions",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + key})
    local = re.match(r"https?://(localhost|127\.)", llm["base_url"])
    opener = urllib.request.build_opener(*([urllib.request.ProxyHandler({})] if local else []))
    attempts = max(1, int(cfg.get("retries", 3)))
    rate_retries = max(0, int(llm.get("rate_limit_retries", 8)))
    rate_limit_wait = float(llm.get("rate_limit_wait", RATE_LIMIT_WAIT))
    min_gap = max(0.0, float(llm.get("min_interval_seconds", 0) or 0))
    attempt = 0
    while attempt < attempts:
        now = time.monotonic()
        if min_gap > 0:
            delay = min_gap - (now - _last_request)
            if delay > 0:
                time.sleep(delay)
                now += delay
        _last_request = now
        try:
            with opener.open(req, timeout=llm.get("timeout", 600)) as r:
                content = json.load(r)["choices"][0]["message"]["content"]
            break
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:4000]
            detail = body[:300]
            if e.code == 429 and re.search(r"per\s*day", body, re.IGNORECASE):
                die("денна квота API вичерпана (модель %s): %s"
                    % (llm["model"], detail[:200]))
            if e.code == 429 and rate_retries > 0:
                rate_retries -= 1
                headers = getattr(e, "headers", None)
                retry_after = headers.get("Retry-After") if headers is not None else None
                try:
                    wait = float(retry_after)
                except (TypeError, ValueError):
                    wait = rate_limit_wait
                print("Ліміт API (429): пауза %ds, спроба %d/%d" %
                      (wait, attempt + 1, attempts), flush=True)
                time.sleep(wait)
                continue
            if not 500 <= e.code < 600 or attempt + 1 == attempts:
                die("LLM відповіла %s після %d спроб: %s "
                    "(якщо не підтримує json_schema, поставте \"json_schema\": false)"
                    % (e.code, attempt + 1, detail))
        except (urllib.error.URLError, OSError) as e:
            if attempt + 1 == attempts:
                die("LLM недоступна після %d спроб: %s. Прогрес збережено, запустіть ще раз."
                    % (attempt + 1, e))
        time.sleep(min(2 ** attempt, 30))
        attempt += 1
    content = re.sub(r"(?s)<think>.*?</think>", "", content or "")
    start, end = content.find("{"), content.rfind("}")
    rows = json.loads(content[start:end + 1])["translations"]
    got = {str(r["id"]): r["uk"] for r in rows}
    if len(rows) != len(ids) or set(got) != set(ids) or not all(isinstance(v, str) for v in got.values()):
        raise ValueError("кількість або id рядків не збігаються")
    return got


def translate_batch(cfg, glossary, batch, context, retries, failures, notes=None):
    """Returns {key: escaped_uk}. Retries bad lines, then splits the batch."""
    if retries < 1:
        raise ValueError("retries має бути не менше 1")
    result, pending = {}, list(batch)
    notes = {} if notes is None else dict(notes)
    last = "немає спроб"
    for _ in range(retries):
        if not pending:
            break
        lines, masks = [], {}
        for i, it in enumerate(pending):
            masked, tokens = protect(it.source)
            masks[str(i)] = tokens
            row = {"id": str(i), "speaker": it.speaker, "en": masked}
            if it.key in notes:
                row["note"] = notes[it.key]
            variables = {p: t for p, t in tokens if p.startswith("[[VAR")}
            if variables:
                row["vars"] = variables
                optional = [p for p, t in variables.items() if replaceable(t, cfg)]
                if optional:
                    row["optional"] = optional
            conditions = {p: t for p, t in tokens if COND.fullmatch(t)}
            if conditions:
                row["conditions"] = conditions
            lines.append(row)
        try:
            got = ask_llm(cfg, glossary, {"context": context, "lines": lines})
        except (ValueError, KeyError, TypeError) as e:
            last = str(e)
            continue
        bad = []
        for i, it in enumerate(pending):
            try:
                restored = restore(got[str(i)], it.source, masks[str(i)], cfg, it.speaker)
            except ValueError as e:
                notes[it.key] = str(e).replace("\r", " ").replace("\n", " ")[:180]
                raw = got.get(str(i), "")[:160].replace("\r", " ").replace("\n", " ")
                last = "%s; модель: %r" % (e, raw)
                bad.append(it)
            else:
                result[it.key] = restored
                notes.pop(it.key, None)
        pending = bad
    if pending:
        if len(pending) > 1 and len(pending) * 2 > len(batch):
            mid = len(pending) // 2
            for half in (pending[:mid], pending[mid:]):
                half_notes = {it.key: notes[it.key] for it in half if it.key in notes}
                result.update(translate_batch(
                    cfg, glossary, half, context, retries, failures, notes=half_notes))
        else:
            for it in pending:
                failures.append((it, notes.get(it.key, last)))
    return result


def apply(lines, items, values):
    for it in items:
        if it.key in values:
            a, b = it.span
            lines[it.line] = lines[it.line][:a] + values[it.key] + lines[it.line][b:]
    return "".join(lines)


def tl_files(cfg, only=None):
    base = tl_dir(cfg)
    if not base.is_dir():
        die("немає %s, спершу виконайте templates" % base)
    for p in sorted(base.rglob("*.rpy")):
        rel = p.relative_to(base).as_posix()
        if rel not in GENERATED and (not only or any(fnmatch.fnmatch(rel, g) for g in only)):
            yield p, rel


def translation_index(cfg, only=None):
    index = {}
    for path, rel in tl_files(cfg, only):
        for it in parse(read_text(path))[1]:
            index.setdefault(it.key, []).append((rel, it))
    return index


def review_config_label(path):
    if path is None:
        return "?"
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except (OSError, ValueError):
        return path.name


def review_config_candidates(cfg, args):
    """Read existing JSON configs without changing them."""
    paths = []
    configured = getattr(args, "config", None)
    if configured:
        paths.append(Path(configured).resolve())
    for pattern in ("*.json", ".mamay-config-*.json"):
        paths.extend(ROOT.glob(pattern))
    if not configured:
        paths.append(None)  # direct cmd_review callers may supply an in-memory cfg
    seen, candidates = set(), []
    for path in paths:
        if path is None:
            candidates.append((None, cfg))
            continue
        try:
            resolved = path.resolve()
            if str(resolved) in seen:
                continue
            seen.add(str(resolved))
            raw = json.loads(resolved.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict) or not isinstance(raw.get("llm"), dict):
            continue
        candidate = dict(raw)
        base = resolved.parent
        for key in ("game_dir", "sdk_dir", "workspace", "cache", "glossary",
                    "fonts_dir", "build_dir", "unrpyc", "test_game_dir"):
            if candidate.get(key):
                p = Path(candidate[key])
                candidate[key] = p if p.is_absolute() else base / p
        candidates.append((resolved, candidate))
    return candidates


def review_fingerprints(candidates, rels):
    """Map cache fingerprints to config/model using file-specific glossaries."""
    fingerprints = {}
    for path, candidate in candidates:
        llm = candidate.get("llm", {})
        if not all(isinstance(llm.get(key), str) and llm.get(key)
                   for key in ("base_url", "model")):
            continue
        try:
            glossary_name = candidate.get("glossary")
            glossary_path = Path(glossary_name) if glossary_name else None
            glossary = (read_text(glossary_path)
                        if glossary_path and glossary_path.exists() else "{}")
            json.loads(glossary)  # match translate's fail-early behavior
            for rel in rels:
                fingerprint = cache_fingerprint(
                    candidate, glossary + "\nCurrent script file: " + rel)
                fingerprints.setdefault(
                    fingerprint, (review_config_label(path), llm["model"]))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, SystemExit):
            continue
    return fingerprints


def cmd_review(cfg, args):
    cache_path = Path(cfg["cache"])
    rows = []
    if cache_path.exists():
        for raw_line in cache_path.read_bytes().splitlines():
            try:
                row = json.loads(raw_line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue
            if (isinstance(row, dict)
                    and all(isinstance(row.get(field), str)
                            for field in ("key", "uk", "fp"))):
                rows.append(row)
    only = getattr(args, "only", None) or None
    index = translation_index(cfg, only) if rows else {}
    selected = []
    for row in rows:
        candidates = index.get(row["key"], [])
        if only and not candidates:
            continue
        rel, it = candidates[0] if candidates else ("?", None)
        selected.append((row, rel, it))
    rels = sorted({rel for _row, rel, _it in selected if rel != "?"})
    fingerprints = review_fingerprints(review_config_candidates(cfg, args), rels)
    output = Path(getattr(args, "out", None) or ROOT / "logs" / "cache_review.tsv")
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter="\t", lineterminator="\n")
    writer.writerow(["key", "file", "speaker", "en", "uk", "fp", "model", "config"])
    for row, rel, it in selected:
        model, config = "?", "?"
        # fingerprints stores (config, model); keep the TSV column order explicit.
        config, model = fingerprints.get(row["fp"], ("?", "?"))
        writer.writerow([
            row["key"], rel, it.speaker if it else "?", it.source if it else "?",
            row["uk"], row["fp"], model, config,
        ])
    write_atomic(output, buffer.getvalue())
    print("review: %d рядків -> %s" % (len(selected), output))


def cmd_import_review(cfg, args):
    filename = getattr(args, "file", None)
    if not filename:
        die("import-review потребує FILE.tsv")
    try:
        with open(filename, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t")
            fields = reader.fieldnames
            if not fields:
                print("import-review: imported=0 rejected=0")
                return
            if "key" not in fields or "uk" not in fields:
                die("TSV потребує щонайменше колонки key і uk")
            rows = list(reader)
    except OSError as e:
        die("не вдалося прочитати %s: %s" % (filename, e))
    if not rows:
        print("import-review: imported=0 rejected=0")
        return
    index = translation_index(cfg, getattr(args, "only", None) or None)
    valid, rejected = [], 0
    for number, row in enumerate(rows, 2):
        key, uk = row.get("key") or "", row.get("uk")
        reason = None
        if not key or not isinstance(uk, str):
            reason = "потрібні непорожній key і uk"
        else:
            candidates = index.get(key, [])
            file_name = (row.get("file") or "").replace("\\", "/")
            if file_name and file_name != "?":
                candidates = [entry for entry in candidates if entry[0] == file_name]
            if not candidates:
                reason = "key не знайдено в .rpy"
            else:
                _rel, it = candidates[0]
                errors = line_errors(it.source, uk, cfg, it.speaker)
                if errors:
                    reason = "; ".join(errors)
        if reason is not None:
            rejected += 1
            print("import-review: відхилено рядок %d (%s): %s"
                  % (number, key or "?", reason))
            continue
        valid.append({"key": key, "uk": uk})
    if valid:
        append_manual(manual_cache_path(cfg), valid)
    print("import-review: imported=%d rejected=%d" % (len(valid), rejected))
    if not valid:
        sys.exit(2)


def cmd_translate(cfg, args):
    if args.limit is not None and args.limit < 0:
        die("--limit має бути >= 0")
    key_filter = None
    keys_file = getattr(args, "keys", None)
    if keys_file:
        if args.force:
            die("--force із --keys заборонено")
        try:
            key_filter = {line.strip() for line in read_text(keys_file).splitlines()
                          if line.strip()}
        except OSError as e:
            die("не вдалося прочитати %s: %s" % (keys_file, e))
    retries = cfg.get("retries", 3)
    if type(retries) is not int or retries < 1:
        die("retries має бути цілим числом не менше 1")
    cache = load_cache(cfg["cache"])
    manual = load_manual(manual_cache_path(cfg))
    glossary = read_text(cfg["glossary"]) if cfg["glossary"].exists() else "{}"
    json.loads(glossary)  # fail early on a typo
    size = cfg.get("batch_size", 20)
    budget = float(args.limit) if args.limit is not None else float("inf")
    failures, files = [], list(tl_files(cfg, args.only))
    for path, rel in files:
        if budget <= 0:
            break
        file_glossary = glossary + "\nCurrent script file: " + rel
        fingerprint = cache_fingerprint(cfg, file_glossary)
        lines, items = parse(read_text(path))
        manual_values, manual_keys = {}, set()
        for it in items:
            uk = manual.get(it.key)
            if uk is None or line_errors(it.source, uk, cfg, it.speaker):
                continue
            manual_keys.add(it.key)
            if not it.done or it.current != uk:
                manual_values[it.key] = uk
        if key_filter is None:
            todo = [it for it in items
                    if (args.force or not it.done) and it.key not in manual_keys]
        else:
            todo = [it for it in items
                    if it.key in key_filter and it.key not in manual_keys]
        values = {it.key: it.source for it in todo if not translatable(it.source)}
        todo = [it for it in todo if it.key not in values]
        if not args.force:
            hits = {}
            for it in todo:
                cached = cache.get((fingerprint, it.key))
                if cached is not None and not line_errors(it.source, cached, cfg, it.speaker):
                    hits[it.key] = cached
            values.update(hits)
            todo = [it for it in todo if it.key not in hits]
        values.update(manual_values)
        todo = todo[:int(budget) if budget != float("inf") else None]
        budget -= len(todo)
        file_failures = []
        for i in range(0, len(todo), size):
            batch = todo[i:i + size]
            first = items.index(batch[0])
            context = [{"speaker": it.speaker, "en": it.source,
                        "uk": values.get(it.key, it.current if it.done else "")}
                       for it in items[max(0, first - 6):first]]
            got = translate_batch(cfg, file_glossary, batch, context, retries, file_failures)
            save_cache(cfg["cache"], got.items(), fingerprint)
            cache.update({(fingerprint, key): uk for key, uk in got.items()})
            values.update(got)
            print("  %s: %d/%d" % (rel, min(i + size, len(todo)), len(todo)), flush=True)
        failures.extend((rel, it, why) for it, why in file_failures)
        if values:
            # Re-read so that edits made while the model was working are not lost.
            fresh_lines, fresh = parse(read_text(path))
            allowed = {
                it.key for it in fresh
                if (args.force or not it.done or it.key in manual_values
                    or (key_filter is not None and it.key in key_filter))
            }
            write_atomic(path, apply(fresh_lines, [it for it in fresh if it.key in allowed], values))
    for rel, it, why in failures:
        print("НЕ ПЕРЕКЛАДЕНО (%s): %s:%d key=%s %s: %s"
              % (why, rel, it.line + 1, it.key, it.speaker, it.source))
    print("translate: готово, невдалих рядків: %d" % len(failures))
    if failures:
        sys.exit(2)


def cmd_scan(cfg, args):
    total = done = chars = 0
    variables = {}
    for path, _ in tl_files(cfg, args.only):
        for it in parse(read_text(path))[1]:
            total += 1
            done += it.done
            chars += len(it.source)
            for v in re.findall(r"(?<!\[)\[([^\[\]!]+)(?:![a-z]+)?\]", it.source):
                variables[v] = variables.get(v, 0) + 1
    print("рядків: %d, перекладено: %d, символів оригіналу: %d" % (total, done, chars))
    for v, n in sorted(variables.items(), key=lambda x: -x[1])[:60]:
        print("  [%s]: %d" % (v, n))


# ---------- 5. fonts and autostart ----------
FACES = {"Regular": (False, False), "Bold": (True, False),
         "Italic": (False, True), "BoldItalic": (True, True)}


def write_extras(cfg):
    base, game = tl_dir(cfg), cfg["workspace"] / "game"
    dest = base / "fonts"
    dest.mkdir(parents=True, exist_ok=True)
    for name in ["Montserrat-%s.ttf" % f for f in FACES] + ["OFL.txt"]:
        src = cfg["fonts_dir"] / name
        if not src.exists():
            die("немає %s" % src)
        shutil.copy2(src, dest / name)
    keep = cfg.get("keep_fonts", [])
    originals = {"DejaVuSans.ttf"}
    for p in game.rglob("*"):
        rel = p.relative_to(game).as_posix()
        if p.suffix.lower() in (".ttf", ".otf") and not rel.startswith("tl/"):
            originals.add(rel)
    originals = sorted(f for f in originals if not any(fnmatch.fnmatch(f, k) for k in keep))
    uk = "tl/%s/fonts/Montserrat-%%s.ttf" % LANG
    out = ["init 999 python:", "    for _uk_old in %s:" % json.dumps(originals)]
    for face, (bold, italic) in FACES.items():
        # a file that is already bold/italic keeps that look
        if face == "Regular":
            out.append("        _uk_name = _uk_old.lower()")
        out.append("        config.font_replacement_map[_uk_old, %s, %s] = (\n"
                   "            \"%s\" %% (((\"Bold\" if %s or \"bold\" in _uk_name else \"\")\n"
                   "            + (\"Italic\" if %s or \"italic\" in _uk_name else \"\")) or \"Regular\"), False, False)"
                   % (bold, italic, uk, bold, italic))
    out += ["", "translate %s python:" % LANG]
    for var in ("text_font", "name_text_font", "interface_text_font", "button_text_font",
                "choice_button_text_font"):
        out.append("    gui.%s = \"%s\"" % (var, uk % "Regular"))
    gender_script = gender_rpy(cfg)
    gender_path = base / "uk_gender.rpy"
    if gender_script is None:
        if gender_path.exists():
            gender_path.unlink()
    else:
        write_atomic(gender_path, gender_script)
    write_atomic(base / "fonts.rpy", "\n".join(out) + "\n")
    write_atomic(base / "init_lang.rpy",
                 "define config.language = \"%s\"\n\n"
                 "init 999 python:\n    _preferences.language = \"%s\"\n" % (LANG, LANG))


# ---------- 6. validation and packaging ----------
def line_errors(source, current, cfg=None, speaker=None):
    if current in ("", source):
        return []
    errors = []
    stray = stray_branch(current)
    if stray is not None:
        errors.append("зайвий артикль/літера в гілці: %s: %s" % (stray, current))
    if gender_enabled(cfg):
        slashed = slash_gender(current)
        if slashed is not None:
            errors.append("родова форма через слеш «%s» замість {ukg=...}: %s" % (slashed, current))
        formal = player_formal(current, source, speaker)
        if formal is not None:
            errors.append("звертання «%s» до гравця замість «ти»: %s" % (formal, current))
        leaked = untagged_gender(current)
        if leaked is not None:
            errors.append("родова форма «%s» без {ukg=...}: %s" % (leaked, current))
        for _ in ukg_errors(current):
            errors.append("некоректний {ukg=...} (треба 3 непорожні форми): %s" % current)
    elif re.search(r"\{ukg=", current):
        errors.append("{ukg=...} використано, хоча gender.enabled=false: %s" % current)
    bare = GTAG.sub("", current)
    want, got = TOKEN.findall(source), TOKEN.findall(bare)
    lost = [t for t in want if not replaceable(t, cfg) and want.count(t) != got.count(t)]
    added = [t for t in got if got.count(t) > want.count(t)]
    rest = TOKEN.sub("", bare)
    if lost or added or re.search(r"[\[\]{}]", rest) or (tags_nest(source) and not tags_nest(current)):
        errors.append("теги/змінні не збігаються: %s" % current)
    return errors


def check_files(cfg):
    errors, empty = [], 0
    for path, rel in tl_files(cfg):
        for it in parse(read_text(path))[1]:
            if it.current == "" or (it.current == it.source and translatable(it.source)):
                empty += 1
                continue
            errors.extend("%s:%d: %s" % (rel, it.line + 1, error)
                          for error in line_errors(it.source, it.current, cfg, it.speaker))
    return errors, empty


def new_tl_lint_lines(output):
    """Return lint diagnostics introduced by tl files, not inherited from game."""
    diagnostics = {}
    for line in output.splitlines():
        match = re.match(r"^(.+?):(\d+) (.*)$", line)
        if not match:
            continue
        path = match.group(1).replace("\\", "/")
        diagnostics.setdefault(path, []).append((int(match.group(2)), match.group(3)))
    prefix = "game/tl/%s/" % LANG
    bad = []
    for path, entries in diagnostics.items():
        if not path.startswith(prefix):
            continue
        source_path = "game/" + path[len(prefix):]
        inherited = {message for _, message in diagnostics.get(source_path, [])}
        for number, message in entries:
            if message not in inherited:
                bad.append("%s:%d %s" % (path, number, message))
    return bad


def cmd_validate(cfg, args):
    write_extras(cfg)
    errors, empty = check_files(cfg)
    r = run_renpy(cfg, "lint")
    report = cfg["build_dir"] / "lint.txt"
    write_atomic(report, r.stdout)
    bad = new_tl_lint_lines(r.stdout)
    if r.returncode or "Traceback" in r.stdout or bad:
        errors.append("lint: є проблеми, див. %s" % report)
        errors += bad[:20]
    for e in errors:
        print(e)
    print("validate: помилок %d, неперекладених рядків %d" % (len(errors), empty))
    if errors:
        sys.exit(1)
    return empty


def cmd_build(cfg, args):
    empty = cmd_validate(cfg, args)
    if empty and not args.allow_partial:
        die("%d порожніх рядків. Допереведіть або --allow-partial (лишаться англійською)" % empty)
    stage = cfg["build_dir"] / "game" / "tl" / LANG
    if stage.exists():
        shutil.rmtree(stage)
    base = tl_dir(cfg)
    for p in base.rglob("*"):
        rel = p.relative_to(base)
        if not p.is_file() or p.suffix in (".rpyc", ".rpymc", ".tmp", ".bak"):
            continue
        out = stage / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix == ".rpy" and rel.as_posix() not in GENERATED:
            lines, items = parse(read_text(p))
            # an empty string would show a blank line in game
            text = apply(lines, items, {i.key: i.source for i in items if i.current == ""})
            write_atomic(out, text)
        else:
            shutil.copy2(p, out)
    archive = cfg["build_dir"] / "ukrainian_patch.zip"
    with zipfile.ZipFile(str(archive) + ".tmp", "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(cfg["build_dir"]).as_posix())
    os.replace(str(archive) + ".tmp", archive)
    if cfg.get("test_game_dir"):
        shutil.copytree(stage, cfg["test_game_dir"] / "game" / "tl" / LANG, dirs_exist_ok=True)
    print("build:", archive)


COMMANDS = {"extract": cmd_extract, "templates": cmd_templates, "scan": cmd_scan,
            "translate": cmd_translate, "validate": cmd_validate, "build": cmd_build,
            "review": cmd_review, "import-review": cmd_import_review}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=list(COMMANDS) + ["all"])
    p.add_argument("--config", default=str(ROOT / "config.json"))
    p.add_argument("--only", action="append", help="маска файлів у tl/ukrainian, напр. step1*")
    p.add_argument("--limit", type=int, help="не більше N рядків за запуск")
    p.add_argument("--force", action="store_true", help="перекласти/розпакувати заново")
    p.add_argument("--keys", help="лише key з FILE для translate (один key на рядок)")
    p.add_argument("--allow-partial", action="store_true")
    p.add_argument("--out", help="TSV-файл для review")
    p.add_argument("file", nargs="?", help="TSV-файл для import-review")
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    cfg = load_config(args.config)
    names = ["extract", "templates", "translate", "build"] if args.command == "all" else [args.command]
    if args.command == "all" and args.force:
        die("--force із all заборонено: запускайте extract/translate окремо")
    if args.command == "translate" and args.force and args.keys:
        die("--force із --keys заборонено")
    if args.command == "translate" and args.force and not args.only:
        die("--force для translate дозволено лише разом із --only")
    for name in names:
        COMMANDS[name](cfg, args)


if __name__ == "__main__":
    main()
