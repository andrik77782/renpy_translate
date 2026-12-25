"""End-to-end test with a fake game, fake Ren'Py SDK and fake LLM. python test_pipeline.py"""
import contextlib, io, json, pickle, tempfile, threading, unittest, zipfile, zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
import pipeline as P

TEMPLATE = '''translate ukrainian start_1a:

    # voice "v/a.ogg"
    # e happy "Hi, [name]! {b}Bold{/b} \\"quote\\"\\nnext"
    voice "v/a.ogg"
    e happy ""

translate ukrainian start_2b:

    # "Cove" "Wait (what)?" with vpunch
    "Cove" "" with vpunch

translate ukrainian start_3c:

    # e "Manual line"
    e "Ручний переклад"

translate ukrainian strings:

    old "Start"
    new ""

    old "gui/icon.png"
    new ""
'''
SDK = '''import sys, pathlib
game, cmd = pathlib.Path(sys.argv[1]) / "game", sys.argv[2]
if cmd == "translate":
    f = game / "tl" / "ukrainian" / "script.rpy"
    if not f.exists():
        f.parent.mkdir(parents=True)
        f.write_text(%r, encoding="utf-8")
''' % TEMPLATE
CALLS = []


class LLM(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        lines = json.loads(body["messages"][1]["content"])["lines"]
        CALLS.append(len(lines))
        rows = [{"id": x["id"], "uk": "UK " + x["en"]} for x in lines]
        if len(CALLS) == 1:
            rows[0]["uk"] = "lost placeholders {oops"   # must be rejected and retried
        data = json.dumps({"choices": [{"message": {"content": json.dumps({"translations": rows})}}]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def make_rpa(path, files, key=0x42424242):
    blob, index = bytearray(b" " * 34), {}
    for name, data in files.items():
        index[name] = [(len(blob) ^ key, len(data) ^ key, b"")]
        blob += data
    offset = len(blob)
    blob += zlib.compress(pickle.dumps(index, 2))
    blob[:34] = b"RPA-3.0 %016x %08x\n" % (offset, key)
    path.write_bytes(bytes(blob))


class Test(unittest.TestCase):
    def test_force_requires_file_scope(self):
        with tempfile.TemporaryDirectory() as d:
            config = Path(d) / "config.json"
            config.write_text('{"llm":{"base_url":"http://localhost","model":"m"}}',
                              encoding="utf-8")
            with self.assertRaisesRegex(SystemExit, "лише разом із --only"):
                P.main(["translate", "--force", "--config", str(config)])

    def test_replaceable_words_are_configurable(self):
        cfg = {"replaceable": ["choice_word"]}
        self.assertTrue(P.replaceable("[choice_word]", cfg))
        self.assertFalse(P.replaceable("[they]", cfg))
        item = P.Item("key", "You are [choice_word].", "narrator", 0, (0, 0), "")
        with mock.patch.object(P, "ask_llm", return_value={"0": "Тобі пасує."}) as ask:
            result = P.translate_batch(cfg, "", [item], [], 1, [])
        self.assertEqual(result["key"], "Тобі пасує.")
        payload = ask.call_args.args[2]
        self.assertEqual(payload["lines"][0]["optional"], ["[[VAR_0]]"])

    def test_run_renpy_uses_closed_stdin_and_configured_timeout(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "renpy.py").write_text("", encoding="utf-8")
            cfg = {"sdk_dir": root, "workspace": root / "workspace", "renpy_timeout": 9}
            result = SimpleNamespace(stdout="lint output")
            with mock.patch.object(P, "sdk_python", return_value="python"), \
                    mock.patch.object(P.subprocess, "run", return_value=result) as run:
                self.assertIs(P.run_renpy(cfg, "lint"), result)
            self.assertEqual(run.call_args.kwargs["stdin"], P.subprocess.DEVNULL)
            self.assertEqual(run.call_args.kwargs["timeout"], 9)

    def test_run_renpy_reports_timeout(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "renpy.py").write_text("", encoding="utf-8")
            cfg = {"sdk_dir": root, "workspace": root / "workspace", "renpy_timeout": 3}
            expired = P.subprocess.TimeoutExpired(cmd=["renpy"], timeout=3)
            with mock.patch.object(P, "sdk_python", return_value="python"), \
                    mock.patch.object(P.subprocess, "run", side_effect=expired):
                with self.assertRaisesRegex(SystemExit, "timed out after 3 seconds"):
                    P.run_renpy(cfg, "lint")

    def test_new_tl_lint_lines_ignores_inherited_game_warnings(self):
        output = (
            "game/Step 1/prologue5b.rpy:3193 Could not evaluate 'waiter' in the who part of a say statement.\n"
            "game/tl/ukrainian/Step 1/prologue5b.rpy:4297 Could not evaluate 'waiter' in the who part of a say statement.\n"
            "game/tl/ukrainian/fonts.rpy:1 New syntax problem\n"
        )
        self.assertEqual(P.new_tl_lint_lines(output),
                         ["game/tl/ukrainian/fonts.rpy:1 New syntax problem"])

    def test_unrpyc_uses_closed_stdin_and_configured_timeout(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "source/game"
            source.mkdir(parents=True)
            (source / "script.rpyc").write_bytes(b"compiled")
            tool = root / "unrpyc.py"
            tool.write_text("", encoding="utf-8")
            cfg = {
                "game_dir": root / "source",
                "workspace": root / "workspace",
                "unrpyc": tool,
                "renpy_timeout": 11,
            }

            def fake_unrpyc(command, **_kwargs):
                Path(command[-1]).with_suffix(".rpy").write_text(
                    "label start:\n", encoding="utf-8")
                return None

            with mock.patch.object(P, "sdk_python", return_value="python"), \
                    mock.patch.object(P.subprocess, "run", side_effect=fake_unrpyc) as run:
                P.cmd_extract(cfg, type("Args", (), {"force": False})())
            self.assertEqual(run.call_args.kwargs["stdin"], P.subprocess.DEVNULL)
            self.assertEqual(run.call_args.kwargs["timeout"], 11)

    def test_extract_rpa_does_not_overwrite_translations(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive = root / "patch.rpa"
            make_rpa(archive, {
                "tl/ukrainian/script.rpy": b"archive translation",
                "script.rpy": b"game script",
            })
            dest = root / "workspace/game"
            translated = dest / "tl/ukrainian/script.rpy"
            translated.parent.mkdir(parents=True)
            translated.write_bytes(b"manual translation")

            count = P.extract_rpa(archive, dest)

            self.assertEqual(count, 1)
            self.assertEqual(translated.read_bytes(), b"manual translation")
            self.assertEqual((dest / "script.rpy").read_bytes(), b"game script")

    def test_write_atomic_retries_permission_error(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "output.txt"
            replace = P.os.replace
            attempts = []

            def replace_with_retries(source, destination):
                attempts.append((source, destination))
                if len(attempts) < 3:
                    raise PermissionError("busy")
                return replace(source, destination)

            with mock.patch.object(P.os, "replace", side_effect=replace_with_retries), \
                    mock.patch.object(P.time, "sleep") as sleep, \
                    mock.patch.object(P.os, "fsync", wraps=P.os.fsync) as fsync:
                P.write_atomic(target, "complete")
            self.assertEqual(target.read_text(encoding="utf-8"), "complete")
            self.assertEqual(len(attempts), 3)
            self.assertEqual(sleep.call_count, 2)
            self.assertEqual([call.args for call in sleep.call_args_list], [(0.2,), (0.2,)])
            fsync.assert_called_once()

    def test_save_cache_reads_only_trailing_byte(self):
        with tempfile.TemporaryDirectory() as d:
            cache_path = Path(d) / "cache.jsonl"
            cache_path.write_bytes(b'{"key":"torn"')
            with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("full read")):
                P.save_cache(cache_path, [("new-key", "uk")], "fp")
            rows = cache_path.read_bytes().splitlines()
            self.assertEqual(json.loads(rows[-1]),
                             {"key": "new-key", "uk": "uk", "fp": "fp"})
            self.assertEqual(rows[0], b'{"key":"torn"')

    def test_cache_fingerprint_invalidates_old_entries(self):
        cfg = {"llm": {"base_url": "http://localhost/v1", "model": "model-a"}}
        fingerprint = P.cache_fingerprint(cfg, "{}")
        self.assertEqual(fingerprint, P.cache_fingerprint(cfg, "{}"))
        changed_glossary = P.cache_fingerprint(cfg, '{"name": "new"}')
        changed_model = P.cache_fingerprint(
            {"llm": {"base_url": "http://localhost/v1", "model": "model-b"}}, "{}")
        with mock.patch.object(P, "SYSTEM", P.SYSTEM + "\nAdditional prompt rule."):
            changed_prompt = P.cache_fingerprint(cfg, "{}")
        self.assertNotEqual(fingerprint, changed_glossary)
        self.assertNotEqual(fingerprint, changed_model)
        self.assertNotEqual(fingerprint, changed_prompt)

        with tempfile.TemporaryDirectory() as d:
            cache_path = Path(d) / "cache.jsonl"
            cache_path.write_text('{"key":"line-key","uk":"legacy"}\n', encoding="utf-8")
            self.assertEqual(P.load_cache(cache_path), {})
            P.save_cache(cache_path, [("line-key", "cached")], fingerprint)
            cache = P.load_cache(cache_path)
            self.assertEqual(cache[(fingerprint, "line-key")], "cached")
            self.assertNotIn((changed_glossary, "line-key"), cache)

    def test_cached_translation_is_revalidated_before_use(self):
        source_text = (
            'translate ukrainian start:\n\n'
            '    # e "You imagined it."\n'
            '    e ""\n'
        )
        corrected = "{ukg=ти уявив|ти уявила|ти уявили}."
        for cached, expected_calls in (("Ти уявив це.", 1), ("Ти просто йдеш.", 0)):
            with self.subTest(cached=cached), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                tl = root / "game/tl/ukrainian"
                tl.mkdir(parents=True)
                path = tl / "script.rpy"
                path.write_text(source_text, encoding="utf-8")
                cfg = {
                    "workspace": root,
                    "cache": root / "cache.jsonl",
                    "glossary": root / "glossary.json",
                    "retries": 1,
                    "llm": {"base_url": "http://localhost/v1", "model": "m"},
                }
                item = P.parse(source_text)[1][0]
                file_glossary = "{}\nCurrent script file: script.rpy"
                fingerprint = P.cache_fingerprint(cfg, file_glossary)
                P.save_cache(cfg["cache"], [(item.key, cached)], fingerprint)
                args = type("Args", (), {
                    "limit": None, "only": None, "force": False,
                })()
                with mock.patch.object(P, "ask_llm", return_value={"0": corrected}) as ask:
                    P.cmd_translate(cfg, args)
                self.assertEqual(ask.call_count, expected_calls)
                self.assertIn(corrected if expected_calls else cached,
                              P.parse(path.read_text(encoding="utf-8"))[1][0].current)

    def test_manual_override_rewrites_rpy_without_llm(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "game/tl/ukrainian/script.rpy"
            path.parent.mkdir(parents=True)
            source_text = (
                'translate ukrainian start:\n\n'
                '    # e "Hello"\n'
                '    e "Старий"\n'
            )
            path.write_text(source_text, encoding="utf-8")
            item = P.parse(source_text)[1][0]
            cache_dir = root / "cache"
            P.append_manual(cache_dir / "manual.jsonl",
                            [{"key": item.key, "uk": "Привіт"}])
            cfg = {
                "workspace": root, "cache": cache_dir / "translations.jsonl",
                "glossary": root / "glossary.json",
                "llm": {"base_url": "http://localhost/v1", "model": "m"},
            }
            args = type("Args", (), {"limit": None, "only": None, "force": False})()
            with mock.patch.object(P, "ask_llm") as ask:
                P.cmd_translate(cfg, args)
            ask.assert_not_called()
            current = P.parse(path.read_text(encoding="utf-8"))[1][0].current
            self.assertEqual(current, "Привіт")

    def test_invalid_manual_override_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "game/tl/ukrainian/script.rpy"
            path.parent.mkdir(parents=True)
            source_text = (
                'translate ukrainian start:\n\n'
                '    # e "Hello [name]"\n'
                '    e ""\n'
            )
            path.write_text(source_text, encoding="utf-8")
            item = P.parse(source_text)[1][0]
            cache_dir = root / "cache"
            P.append_manual(cache_dir / "manual.jsonl",
                            [{"key": item.key, "uk": "Привіт"}])
            cfg = {
                "workspace": root, "cache": cache_dir / "translations.jsonl",
                "glossary": root / "glossary.json",
                "llm": {"base_url": "http://localhost/v1", "model": "m"},
            }
            args = type("Args", (), {"limit": None, "only": None, "force": False})()
            with mock.patch.object(P, "ask_llm", return_value={"0": "Привіт [name]"}) as ask:
                P.cmd_translate(cfg, args)
            ask.assert_called_once()
            current = P.parse(path.read_text(encoding="utf-8"))[1][0].current
            self.assertEqual(current, "Привіт [name]")

    def test_import_review_appends_valid_and_rejects_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "game/tl/ukrainian/script.rpy"
            path.parent.mkdir(parents=True)
            source_text = (
                'translate ukrainian first:\n\n'
                '    # e "Hello"\n'
                '    e ""\n\n'
                'translate ukrainian second:\n\n'
                '    # e "Hello [name]"\n'
                '    e ""\n'
            )
            path.write_text(source_text, encoding="utf-8")
            items = P.parse(source_text)[1]
            tsv = root / "review.tsv"
            tsv.write_text(
                "key\tuk\n" + items[0].key + "\tПривіт\n"
                + items[1].key + "\tБез змінної\n", encoding="utf-8")
            cfg = {"workspace": root, "cache": root / "cache/translations.jsonl",
                   "glossary": root / "glossary.json"}
            args = type("Args", (), {"file": str(tsv), "only": None})()
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                P.cmd_import_review(cfg, args)
            self.assertIn("imported=1 rejected=1", output.getvalue())
            manual = P.load_manual(root / "cache/manual.jsonl")
            self.assertEqual(manual, {items[0].key: "Привіт"})

    def test_review_exports_source_and_translation_by_key(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "game/tl/ukrainian/script.rpy"
            path.parent.mkdir(parents=True)
            source_text = (
                'translate ukrainian start:\n\n'
                '    # e "Hello"\n'
                '    e ""\n'
            )
            path.write_text(source_text, encoding="utf-8")
            item = P.parse(source_text)[1][0]
            cache = root / "cache/translations.jsonl"
            cache.parent.mkdir(parents=True)
            cache.write_text(json.dumps(
                {"key": item.key, "uk": "Привіт", "fp": "unknown"},
                ensure_ascii=False) + "\n", encoding="utf-8")
            output = root / "logs/review.tsv"
            cfg = {"workspace": root, "cache": cache,
                   "glossary": root / "glossary.json"}
            args = type("Args", (), {
                "only": None, "out": str(output), "config": None,
            })()
            with mock.patch.object(P, "review_config_candidates", return_value=[]):
                P.cmd_review(cfg, args)
            with open(output, encoding="utf-8", newline="") as f:
                rows = list(P.csv.DictReader(f, delimiter="\t"))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["key"], item.key)
            self.assertEqual(rows[0]["en"], "Hello")
            self.assertEqual(rows[0]["uk"], "Привіт")

    def test_translate_batch_rejects_zero_retries(self):
        item = P.Item("key", "Hello", "narrator", 0, (0, 5), "")
        with self.assertRaisesRegex(ValueError, "retries"):
            P.translate_batch({}, "", [item], [], 0, [])

    def test_translate_batch_retry_includes_rejection_note(self):
        items = [
            P.Item("bad", "You imagined.", "narrator", 0, (0, 0), ""),
            P.Item("good", "They walked.", "narrator", 1, (0, 0), ""),
        ]
        payloads = []

        def fake_ask(_cfg, _glossary, payload):
            payloads.append(payload)
            if len(payloads) == 1:
                return {"0": "Ти уявив.", "1": "Він йшов."}
            return {"0": "Ти {ukg=уявив|уявила|уявили}."}

        with mock.patch.object(P, "ask_llm", side_effect=fake_ask):
            result = P.translate_batch({}, "", items, [], 2, [])
        self.assertEqual(len(payloads), 2)
        self.assertNotIn("note", payloads[0]["lines"][0])
        self.assertNotIn("note", payloads[0]["lines"][1])
        self.assertEqual(len(payloads[1]["lines"]), 1)
        self.assertIn("родова форма", payloads[1]["lines"][0]["note"])
        self.assertEqual(result["good"], "Він йшов.")

    def test_equal_ukg_forms_are_collapsed(self):
        source = "You lived."
        tag = "{ukg=живеш|живеш|живеш}"
        self.assertEqual(P.restore(tag, source, []), "живеш")
        self.assertEqual(P.line_errors(source, tag), [])
        with self.assertRaisesRegex(ValueError, "родова форма"):
            P.restore("Ти {ukg=йшов|йшов|йшов}.", "You walked.", [])
        different = "{ukg=бачив|бачила|бачило}"
        self.assertEqual(P.restore(different, "You saw.", []), different)

    def test_translate_failure_reports_file_line_and_exits_nonzero(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            tl = root / "game/tl/ukrainian"
            tl.mkdir(parents=True)
            (tl / "script.rpy").write_text(
                'translate ukrainian start:\n\n    # e "Hello"\n    e ""\n',
                encoding="utf-8")
            cfg = {"workspace": root, "cache": root / "cache.jsonl",
                   "glossary": root / "glossary.json",
                   "llm": {"base_url": "http://localhost/v1", "model": "m"}}
            args = SimpleNamespace(limit=None, only=None, force=False)

            def fail_batch(_cfg, _glossary, batch, _context, _retries, failures):
                failures.append((batch[0], "test failure"))
                return {}

            output = io.StringIO()
            with mock.patch.object(P, "translate_batch", side_effect=fail_batch), \
                    contextlib.redirect_stdout(output):
                with self.assertRaises(SystemExit) as exc:
                    P.cmd_translate(cfg, args)
            self.assertEqual(exc.exception.code, 2)
            self.assertIn("script.rpy:4", output.getvalue())
            self.assertIn("key=start:0:", output.getvalue())

    def test_protect_literal_closing_brackets(self):
        for source in ("A lone ] bracket", "{{literal}}", "{{x}"):
            with self.subTest(source=source):
                masked, tokens = P.protect(source)
                self.assertEqual(P.restore(masked, source, tokens), source)

    def test_protect_strftime_directives(self):
        source = "%A %B %a %b"
        masked, tokens = P.protect(source)
        self.assertEqual([token for _, token in tokens], ["%A", "%B", "%a", "%b"])
        self.assertEqual(P.restore(masked, source, tokens), source)

    def test_translate_batch_does_not_split_small_remainder(self):
        items = [
            P.Item("0", "Good 0", "narrator", 0, (0, 0), ""),
            P.Item("1", "Bad 1", "narrator", 1, (0, 0), ""),
            P.Item("2", "Good 2", "narrator", 2, (0, 0), ""),
        ]

        def fake_ask(_cfg, _glossary, payload):
            return {row["id"]: ("bad" if row["en"].startswith("Bad") else "ok")
                    for row in payload["lines"]}

        def fake_restore(translated, *_args):
            if translated == "bad":
                raise ValueError("rejected translation")
            return translated

        failures = []
        with mock.patch.object(P, "ask_llm", side_effect=fake_ask) as ask, \
                mock.patch.object(P, "restore", side_effect=fake_restore):
            result = P.translate_batch({}, "", items, [], 1, failures)
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0][0].key, "1")
        self.assertIn("rejected translation", failures[0][1])
        self.assertEqual(set(result), {"0", "2"})

    def test_translate_batch_splits_systematic_failure(self):
        items = [
            P.Item(str(i), ("Bad %d" % i if i < 3 else "Good %d" % i),
                   "narrator", i, (0, 0), "")
            for i in range(4)
        ]

        def fake_ask(_cfg, _glossary, payload):
            return {row["id"]: ("bad" if row["en"].startswith("Bad") else "ok")
                    for row in payload["lines"]}

        def fake_restore(translated, *_args):
            if translated == "bad":
                raise ValueError("rejected translation")
            return translated

        failures = []
        with mock.patch.object(P, "ask_llm", side_effect=fake_ask) as ask, \
                mock.patch.object(P, "restore", side_effect=fake_restore):
            result = P.translate_batch({}, "", items, [], 1, failures)
        self.assertGreater(ask.call_count, 1)
        self.assertEqual(len(failures), 3)
        self.assertEqual({item.key for item, _why in failures}, {"0", "1", "2"})
        self.assertEqual(result, {"3": "ok"})

    def test_translate_batch_single_failure_does_not_recurse(self):
        item = P.Item("0", "Bad 0", "narrator", 0, (0, 0), "")
        failures = []
        with mock.patch.object(P, "ask_llm", return_value={"0": "bad"}) as ask, \
                mock.patch.object(P, "restore", side_effect=ValueError("rejected translation")):
            result = P.translate_batch({}, "", [item], [], 1, failures)
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(result, {})
        self.assertEqual(len(failures), 1)
        self.assertIn("rejected translation", failures[0][1])

    def test_ask_llm_daily_quota_fails_without_sleep(self):
        for body in ("Generate content requests per day limit exceeded",
                     "Generate content requests PerDay limit exceeded"):
            with self.subTest(body=body):
                error = P.urllib.error.HTTPError(
                    "http://local", 429, "limited", {}, io.BytesIO(body.encode("utf-8")))
                opener = mock.Mock()
                opener.open.side_effect = error
                cfg = {"retries": 3, "llm": {
                    "base_url": "http://local/v1", "model": "m", "json_schema": False,
                    "rate_limit_retries": 3,
                }}
                with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                        mock.patch.object(P.time, "sleep") as sleep:
                    with self.assertRaises(SystemExit) as exc:
                        P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
                self.assertIn("денна квота API вичерпана", str(exc.exception))
                opener.open.assert_called_once()
                sleep.assert_not_called()

    def test_ask_llm_minute_quota_keeps_retry_path(self):
        translated = {"translations": [{"id": "0", "uk": "Привіт"}]}
        response = json.dumps({"choices": [{"message": {"content": json.dumps(translated)}}]}).encode("utf-8")
        error = P.urllib.error.HTTPError(
            "http://local", 429, "limited", {},
            io.BytesIO(b"exceeded your current quota; please retry in 30s"))
        opener = mock.Mock()
        opener.open.side_effect = [error, io.BytesIO(response)]
        cfg = {"retries": 1, "llm": {
            "base_url": "http://local/v1", "model": "m", "json_schema": False,
            "rate_limit_retries": 1, "rate_limit_wait": 30,
        }}
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.object(P.time, "sleep") as sleep, \
                mock.patch.object(P, "_last_request", 0.0), \
                contextlib.redirect_stdout(io.StringIO()):
            result = P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
        self.assertEqual(result, {"0": "Привіт"})
        self.assertEqual(opener.open.call_count, 2)
        sleep.assert_called_once_with(30.0)

    def test_ask_llm_retries_transient_http_error(self):
        translated = {"translations": [{"id": "0", "uk": "Вітаю"}]}
        response_body = json.dumps({
            "choices": [{"message": {"content": json.dumps(translated)}}]
        }).encode("utf-8")
        opener = mock.Mock()
        opener.open.side_effect = [
            P.urllib.error.HTTPError("http://local", 503, "busy", {}, io.BytesIO(b"busy")),
            io.BytesIO(response_body),
        ]
        cfg = {"retries": 2, "llm": {"base_url": "http://local/v1", "model": "m",
                                     "json_schema": False}}
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.object(P.time, "sleep") as sleep:
            self.assertEqual(P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]}),
                             {"0": "Вітаю"})
        self.assertEqual(opener.open.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_ask_llm_retries_network_error(self):
        translated = {"translations": [{"id": "0", "uk": "Вітаю"}]}
        response_body = json.dumps({
            "choices": [{"message": {"content": json.dumps(translated)}}]
        }).encode("utf-8")
        opener = mock.Mock()
        opener.open.side_effect = [
            P.urllib.error.URLError("temporary disconnect"),
            io.BytesIO(response_body),
        ]
        cfg = {"retries": 2, "llm": {"base_url": "http://local/v1", "model": "m",
                                     "json_schema": False}}
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.object(P.time, "sleep"):
            self.assertEqual(P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]}),
                             {"0": "Вітаю"})
        self.assertEqual(opener.open.call_count, 2)

    def test_ask_llm_does_not_retry_client_error(self):
        opener = mock.Mock()
        opener.open.side_effect = P.urllib.error.HTTPError(
            "http://local", 400, "bad request", {}, io.BytesIO(b"bad request"))
        cfg = {"retries": 3, "llm": {"base_url": "http://local/v1", "model": "m",
                                 "json_schema": False}}
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.object(P.time, "sleep") as sleep:
            with self.assertRaises(SystemExit):
                P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
        self.assertEqual(opener.open.call_count, 1)
        sleep.assert_not_called()

    def test_restore_var_demasking(self):
        source = ("Well, either way, that meant every one of you would be going to the dance hall. "
                  "[qiu.nickname]'s parents had already promised to drive you. You couldn't miss it.")
        masked, tokens = P.protect(source)
        self.assertIn("[[VAR_0]]", masked)
        uk = ("Ну, в будь-якому разі, це означало, що всі ви підете до танцювальної зали. "
              "[qiu.nickname]'s батьки вже пообіцяли вас підвезти. Ви не могли це пропустити.")
        restored = P.restore(uk, source, tokens)
        self.assertIn("[qiu.nickname]", restored)
        with self.assertRaises(ValueError):
            P.restore(uk.replace("[qiu.nickname]", ""), source, tokens)
        with self.assertRaises(ValueError):
            P.restore(uk.replace("[qiu.nickname]", "[[VAR_0]] [[VAR_0]]"), source, tokens)

    def test_gender_restore(self):
        source = "On a moment you imagined, as if everything were..."
        _, tokens = P.protect(source)
        rejected = (
            "На мить ти уявив, як би все було…",
            "Ти знав, що це нормально; ти вже так робив, але Тамарак — ні.",
            "Ти ніколи не знав.",
        )
        for uk in rejected:
            with self.subTest(uk=uk):
                with self.assertRaisesRegex(ValueError, "ukg"):
                    P.restore(uk, source, tokens)
        accepted = (
            "На мить {ukg=ти уявив|ти уявила|ти уявили}, як би все було…",
            "Ти просто йдеш поруч із ними.",
            "Коли ми були тут дуже давно, ти {ukg=сказав|сказала|сказали}, що є особлива річ",
        )
        for uk in accepted:
            with self.subTest(uk=uk):
                P.restore(uk, source, tokens)

    def test_untagged_gender(self):
        self.assertIsNone(P.untagged_gender("Ти вже знаєш"))
        self.assertEqual(P.untagged_gender("Ти вже так робив"), "робив")
        self.assertIsNone(P.untagged_gender("Ти знов тут?"))
        self.assertIsNone(P.untagged_gender("Ти інколи там."))
        self.assertIsNone(P.untagged_gender("Ти тепло вдягнений."))
        self.assertEqual(P.untagged_gender("Ти знов приїхав."), "приїхав")
        self.assertEqual(P.untagged_gender("Ти ніколи не знав."), "знав")
        self.assertEqual(P.untagged_gender("Ти ніколи не приїхав."), "приїхав")
        self.assertEqual(P.untagged_gender("Ти навколо бачив?"), "бачив")
        self.assertEqual(P.untagged_gender("Ти світло згадав."), "згадав")

    def test_slash_gender(self):
        source = "You walked."
        rejected = (
            "Ти просто йшов/йшла поруч із ними.",
            "На мить ти уявив/уявила… коли ти вперше сюди приїхав/приїхала…",
        )
        for uk in rejected:
            with self.subTest(uk=uk):
                self.assertIsNotNone(P.slash_gender(uk))
                self.assertTrue(any("через слеш" in error
                                    for error in P.line_errors(source, uk)))
                with self.assertRaisesRegex(ValueError, "родова форма через слеш"):
                    P.restore(uk, source, [])
        for uk in ("Так/ні", "він/вона"):
            with self.subTest(accepted=uk):
                self.assertIsNone(P.slash_gender(uk))
                self.assertEqual(P.line_errors(source, uk), [])
        self.assertEqual(P.slash_gender("Він рад/рада"), "рад/рада")

    def test_gemma100_real_pairs_accepted(self):
        rows = (
            (
                "a354a361",
                "That was another thing you had in common, you guessed.",
                "Це була ще одна спільна риса, на твою думку.",
            ),
            (
                "cf056133",
                "Too bad for him, and good for you! You could drink milk by the gallon if you wanted.",
                "Шкода для нього, і добре для тебе! Ти міг(-ла/-ло) пити молоко галонами, якби захотів(-ла/-ло).",
            ),
            (
                "48f554ba",
                "You'd just witnessed an incredible downside of being so well-known: everybody was aware of what you weren't supposed to be doing and could call you out on it.",
                "Ти щойно став(-ла/-ло) свідком неймовірного мінуса того, щоб бути таким відомим: усі знають, чого тобі не слід робити, і можуть вказати на це.",
            ),
            (
                "5db1c062",
                "Tamarack couldn't remain quiet any longer. You were honestly surprised she'd waited as long as she did.",
                "Тамарак більше не могла мовчати. Ти щиро здивувався(-лась/-лося), що вона чекала так довго.",
            ),
        )
        for key, source, current in rows:
            with self.subTest(key=key):
                self.assertEqual(P.line_errors(source, current, None, "narrator"), [])
                self.assertEqual(P.restore(current, source, [], None, "narrator"), current)

    def test_player_formal(self):
        source = ("You were simply walking alongside them. Your own two feet were your only way around the world. "
                  "Unless [opal.name!c] could drive you somewhere.")
        current = ("Ви просто йшли поруч із ними. Ваші власні дві ноги були єдиним способом пересуватися світом. "
                   "Хіба що [opal.name!c] міг би вас кудись відвезти.")
        self.assertEqual(P.player_formal(current, source, "narrator"), "ви")
        self.assertTrue(any("звертання «ви»" in error
                            for error in P.line_errors(source, current, speaker="narrator")))

        plural_source = ("Riding meant {if=s1end.using_wheels}you'd{else}someone could{/else} get into a heated building again sooner, "
                         "and pumping one or two legs as hard as {if=s1end.using_wheels}you three{else}they{/else} could protected "
                         "{if=s1end.using_wheels}yourselves{else}Tamarack and Qiu{/else} from turning into popsicles stuck on the side of the street.")
        plural_current = ("Їхати означало {if=s1end.using_wheels}ви б{else}хтось міг{/else} швидше потрапити в тепле приміщення, "
                          "і напружувати одну чи дві ноги так сильно, як {if=s1end.using_wheels}ви троє{else}вони{/else} могли, "
                          "захищало {if=s1end.using_wheels}вас{else}Тамарак і Цю{/else} від перетворення на бурульки, "
                          "що застрягли на узбіччі вулиці.")
        self.assertIsNone(P.player_formal(plural_current, plural_source, "narrator"))
        self.assertFalse(any("замість «ти»" in error
                             for error in P.line_errors(plural_source, plural_current, speaker="narrator")))

        for speaker in ("tam", None):
            with self.subTest(speaker=speaker):
                self.assertIsNone(P.player_formal("Ви йшли.", "You walked.", speaker))
                self.assertEqual(P.line_errors("You walked.", "Ви йшли.", speaker=speaker), [])
        self.assertIsNone(P.player_formal("Ви йшли.", "They walked.", "narrator"))
        self.assertEqual(P.line_errors("They walked.", "Ви йшли.", speaker="narrator"), [])

    def test_player_formal_restore(self):
        source = "For a moment, you imagined what it might have been like..."
        _, tokens = P.protect(source)
        with self.assertRaisesRegex(ValueError, "звертання «ви» до гравця замість «ти»"):
            P.restore("На мить ви уявили…", source, tokens, speaker="narrator")

    def test_player_formal_plural_real_lines(self):
        rows = (
            (
                "You didn't get why she was that bothered. Neither of you said {i}when{/i} it'd happen.",
                "Тобі не було зрозуміло, чому вона так переймається. Жоден із вас не сказав{i}, коли це станеться{/i}.",
            ),
            (
                "Qiu tipped his own head back. He stared at the canopy your group walked under, and scooted{if=s1end.using_wheels and prologue.ride!='scooter'}, and also {if=prologue.ride!='bike'}skated{else}biked{/else}{/if} under.",
                "Цю закинув голову назад. Він дивився на навіс, під яким пройшла ваша група, і проїхав на самокаті{if=s1end.using_wheels and prologue.ride!='scooter'}, а також {if=prologue.ride!='bike'}поковзався{else}проїхав на велосипеді{/else}{/if} під ним.",
            ),
            (
                "Well, either way, that meant every one of you would be going to the dance hall. [qiu.nickname]'s parents had already promised to drive you. You couldn't miss it.",
                "Отже, так чи інакше, це означало, що всі ви підете до танцювального залу. Батьки [qiu.nickname] уже пообіцяли підвезти вас. Ви не могли це пропустити.",
            ),
        )
        for source, current in rows:
            with self.subTest(source=source[:45]):
                self.assertEqual(P.line_errors(source, current, None, "narrator"), [])

    def test_player_formal_var_plural_real_lines_1153_1657(self):
        rows = (
            (1153, "That was right. Qiu and you were already great friends.",
             "Це було правдою. Цю і ви вже були чудовими друзями."),
            (1657, "You and [opal.term!l] kept walking together up the stairs. In the hall, your paths parted ways.",
             "Ви та [opal.term!l] продовжували йти разом сходами. У залі ваші шляхи розійшлися."),
        )
        for line, source, current in rows:
            with self.subTest(line=line):
                self.assertIsNone(P.player_formal(current, source, "narrator"))
                self.assertEqual(P.line_errors(source, current, None, "narrator"), [])

    def test_player_formal_plural_fall_end1_real_lines(self):
        rows = (
            (
                "fall_end1_824b3bd6",
                "It wasn't unusual for three very different people to leave at the exact same time. Obviously, you'd be going the same way.",
                "Не було нічого незвичайного в тому, що троє дуже різних людей вирушили додому одночасно. Звісно, ви йшли тим самим шляхом.",
            ),
            (
                "fall_end1_c5f4e8f5",
                "It was one of those unusual afternoons where three very different people left at the exact same time, and obviously you'd be going the same way.",
                "Був один із тих незвичайних днів, коли троє дуже різних людей вирушили додому одночасно, і, звісно, ви йшли тим самим шляхом.",
            ),
        )
        for key, source, current in rows:
            with self.subTest(key=key):
                self.assertIsNone(P.player_formal(current, source, "narrator"))
                self.assertEqual(P.line_errors(source, current, None, "narrator"), [])

    def test_player_formal_real_singular_lines(self):
        rows = (
            (
                "What had you done for that many weeks?! You couldn't remember a lot of specifics off the top of your head. It mushed together into flashes of a classroom, a bedroom, and {if=prologue.forest_opinion=='like'}forest paths{else}sidewalks{/else}.",
                "Що ви робили стільки тижнів?! Ви не могли згадати багато конкретики з голови. Все злилося в спогади про клас, спальню і {if=prologue.forest_opinion=='like'}лісові стежки{else}тротуари{/else}.",
            ),
        )
        for source, current in rows:
            with self.subTest(source=source[:45]):
                errors = P.line_errors(source, current, None, "narrator")
                self.assertTrue(any("замість «ти»" in error for error in errors), errors)

    def test_stray_branch(self):
        source = ("Tamarack drifted down the road on {if=mix.tam_sticker or wheels_moment.played}her{else}a{/else} "
                  "sticker-covered scooter.")
        current = ("Тамарак пливла дорогою на {if=mix.tam_sticker or wheels_moment.played}своєму{else}а{/else} "
                   "вкритому наліпками скутері.")
        disabled = {"gender": {"enabled": False}}
        _, tokens = P.protect(source)
        self.assertEqual(P.stray_branch(current), "а")
        self.assertTrue(any("зайвий артикль/літера в гілці" in error
                            for error in P.line_errors(source, current, disabled, "narrator")))
        masked_current, _ = P.protect(current)
        with self.assertRaisesRegex(ValueError, "зайвий артикль/літера в гілці"):
            P.restore(masked_current, source, tokens, disabled, "narrator")

        accepted = (
            ("{if=x}her{else}a{/else}", "{if=x}її{else}{/else}"),
            ("{if=x}he{else}she{/if}", "{if=x}я{else}він{/if}"),
            ("{if=x}the {/if}word", "{if=x}a {/if}word"),
        )
        for accepted_source, accepted_current in accepted:
            with self.subTest(current=accepted_current):
                _, tokens = P.protect(accepted_source)
                self.assertIsNone(P.stray_branch(accepted_current))
                masked_current, _ = P.protect(accepted_current)
                P.restore(masked_current, accepted_source, tokens, disabled)
                self.assertFalse(any("зайвий артикль/літера в гілці" in error
                                     for error in P.line_errors(accepted_source, accepted_current, disabled)))
        for branch in ("a", "an", "the", "а", "о"):
            with self.subTest(branch=branch):
                self.assertEqual(P.stray_branch("{if=x}%s{/if}" % branch), branch)

    def test_gender_skip_restore(self):
        source = "You're here again."
        _, tokens = P.protect(source)
        P.restore("Ти знов тут?", source, tokens)

    def test_gender_rpy_fallbacks(self):
        from types import SimpleNamespace
        ns = {
            "renpy": SimpleNamespace(TEXT_TEXT="text"),
            "config": SimpleNamespace(self_closing_custom_text_tags={}),
            "store": SimpleNamespace(pronoun="he/him"),
        }
        body = P.gender_rpy({"gender": {}}).split("\n", 1)[1]
        body = "\n".join(line[4:] if line.startswith("    ") else line
                         for line in body.splitlines())
        exec(body, ns)
        tag = ns["_uk_gender_tag"]

        def render(argument, pronoun):
            ns["store"].pronoun = pronoun
            return tag(None, argument)[0][1]

        self.assertEqual(render("ч|ж|н", "he/him"), "ч")
        self.assertEqual(render("ч|ж|н", "she/her"), "ж")
        for pronoun in ("they/them", None, "custom"):
            self.assertEqual(render("ч|ж|н", pronoun), "н")
        self.assertEqual(render("a||c", "she/her"), "c")
        self.assertEqual(render("a|b", "they/them"), "b")

    def test_gender_config_custom_variable_and_disabled_mode(self):
        from types import SimpleNamespace

        cfg = {"gender": {
            "enabled": True,
            "pronoun_variable": "player_gender",
            "masculine_values": ["masc"],
            "feminine_values": ["fem"],
        }}
        ns = {
            "renpy": SimpleNamespace(TEXT_TEXT="text"),
            "config": SimpleNamespace(self_closing_custom_text_tags={}),
            "store": SimpleNamespace(player_gender="fem"),
        }
        body = P.gender_rpy(cfg).split("\n", 1)[1]
        body = "\n".join(line[4:] if line.startswith("    ") else line
                         for line in body.splitlines())
        exec(body, ns)
        tag = ns["_uk_gender_tag"]
        self.assertEqual(tag(None, "ч|ж|н")[0][1], "ж")
        ns["store"].player_gender = "masc"
        self.assertEqual(tag(None, "ч|ж|н")[0][1], "ч")

        disabled = {"gender": {"enabled": False}}
        source = "You imagined it."
        _, tokens = P.protect(source)
        P.restore("Ти уявив це.", source, tokens, disabled)
        self.assertNotIn(P.GENDER_SYSTEM, P.system_prompt(disabled))
        self.assertIsNone(P.gender_rpy(disabled))
        with self.assertRaisesRegex(ValueError, "gender.enabled=false"):
            P.restore("{ukg=ти уявив|ти уявила|ти уявили}", source, tokens, disabled)
        self.assertEqual(P.line_errors(source, "Ти уявив це.", disabled), [])
        self.assertTrue(P.line_errors(
            source, "{ukg=ти уявив|ти уявила|ти уявили}", disabled))

    def test_gender_disabled_removes_generated_runtime_tag(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            tl = root / "game/tl/ukrainian"
            tl.mkdir(parents=True)
            (root / "game").mkdir(exist_ok=True)
            generated = tl / "uk_gender.rpy"
            generated.write_text("old generated tag", encoding="utf-8")
            cfg = {
                "workspace": root,
                "fonts_dir": P.ROOT / "assets/fonts",
                "gender": {"enabled": False},
            }
            P.write_extras(cfg)
            self.assertFalse(generated.exists())

    def test_check_files_gender(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            tl = root / "game/tl/ukrainian"
            tl.mkdir(parents=True)
            path = tl / "script.rpy"
            cfg = {"workspace": root}

            def check(current):
                text = ('translate ukrainian start:\n\n'
                        '    # e "You imagined it."\n'
                        '    e "%s"\n') % current
                path.write_text(text, encoding="utf-8")
                return P.check_files(cfg)

            errors, _ = check("Ти уявив…")
            self.assertTrue(any("родова форма" in e and "ukg" in e for e in errors), errors)
            errors, _ = check("На мить {ukg=ти уявив|ти уявила|ти уявили}, як би все було…")
            self.assertEqual(errors, [], errors)
            errors, _ = check("Ти {ukg=лише|}…")
            self.assertTrue(any("некоректний {ukg=" in e for e in errors), errors)

    def test_translate_limit_zero_does_not_call_llm_or_rewrite_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            tl = root / "game/tl/ukrainian"
            tl.mkdir(parents=True)
            path = tl / "script.rpy"
            original = (
                'translate ukrainian start:\n\n'
                '    # e "Hello"\n'
                '    e ""\n'
            )
            path.write_text(original, encoding="utf-8")
            cfg = {
                "workspace": root,
                "cache": root / "cache.jsonl",
                "glossary": root / "glossary.json",
                "llm": {"base_url": "http://localhost/v1", "model": "m"},
            }
            args = type("Args", (), {"limit": 0, "only": None, "force": False})()
            with mock.patch.object(P, "ask_llm") as ask:
                P.cmd_translate(cfg, args)
            ask.assert_not_called()
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_translate_rejects_negative_limit(self):
        args = type("Args", (), {"limit": -1})()
        with self.assertRaisesRegex(SystemExit, "--limit має бути >= 0"):
            P.cmd_translate({}, args)

    def test_translate_keys_retranslates_only_selected_done_key(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "game/tl/ukrainian/script.rpy"
            path.parent.mkdir(parents=True)
            source_text = (
                'translate ukrainian first:\n\n'
                '    # e "Hello"\n'
                '    e "Старий"\n\n'
                'translate ukrainian second:\n\n'
                '    # e "Goodbye"\n'
                '    e "Прощання"\n'
            )
            path.write_text(source_text, encoding="utf-8")
            items = P.parse(source_text)[1]
            keys = root / "keys.txt"
            keys.write_text("\n" + items[0].key + "\n\n", encoding="utf-8")
            cfg = {
                "workspace": root, "cache": root / "cache/translations.jsonl",
                "glossary": root / "glossary.json",
                "llm": {"base_url": "http://localhost/v1", "model": "m"},
            }
            args = type("Args", (), {
                "limit": None, "only": None, "force": False, "keys": str(keys),
            })()
            with mock.patch.object(P, "ask_llm", return_value={"0": "Привіт"}) as ask:
                P.cmd_translate(cfg, args)
            ask.assert_called_once()
            payload = ask.call_args[0][2]
            self.assertEqual([row["en"] for row in payload["lines"]], ["Hello"])
            currents = [it.current for it in P.parse(path.read_text(encoding="utf-8"))[1]]
            self.assertEqual(currents, ["Привіт", "Прощання"])

    def test_translate_rejects_force_with_keys(self):
        args = type("Args", (), {"limit": None, "force": True, "keys": "keys.txt"})()
        with self.assertRaisesRegex(SystemExit, "--force із --keys заборонено"):
            P.cmd_translate({}, args)

    def test_load_cache_skips_invalid_rows(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "cache.jsonl"
            valid = json.dumps(
                {"fp": "fp", "key": "key", "uk": "Привіт"}, ensure_ascii=False
            ).encode("utf-8")
            path.write_bytes(
                b'{"fp":"bad","key":"bad","uk":"' + bytes([0xFF]) + b'"}\n'
                + b"null\n[]\n123\n" + valid + b"\n"
            )
            self.assertEqual(P.load_cache(path), {("fp", "key"): "Привіт"})

    def test_write_atomic_cleans_temp_after_permission_error(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "output.txt"
            with mock.patch.object(P.os, "replace", side_effect=PermissionError("busy")), \
                    mock.patch.object(P.time, "sleep"):
                with self.assertRaises(PermissionError):
                    P.write_atomic(target, "complete")
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(d).glob("*.tmp")), [])

    def test_parse_style_header_with_optional_name(self):
        text = (
            'translate ukrainian start:\n'
            '    # e "Hello"\n'
            '    e ""\n\n'
            'translate ukrainian style default:\n'
            '    # e "Should not become an item"\n'
            '    font "x.ttf"\n\n'
            'translate ukrainian strings:\n'
            '    old "Start"\n'
            '    new ""\n'
        )
        items = P.parse(text)[1]
        self.assertEqual([item.source for item in items], ["Hello", "Start"])
        self.assertEqual([item.key.split(":")[0] for item in items], ["start", "strings"])

    def test_check_files_counts_unchanged_translatable_as_empty(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            tl = root / "game/tl/ukrainian"
            tl.mkdir(parents=True)
            (tl / "script.rpy").write_text(
                'translate ukrainian start:\n\n'
                '    # e "Okay"\n'
                '    e "Okay"\n',
                encoding="utf-8",
            )
            errors, empty = P.check_files({"workspace": root})
            self.assertEqual(errors, [])
            self.assertEqual(empty, 1)

    def test_all(self):
        srv = HTTPServer(("127.0.0.1", 0), LLM)
        server_thread = threading.Thread(target=srv.serve_forever, daemon=True)
        server_thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(server_thread.join, 2)
        self.addCleanup(srv.shutdown)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "steam/game").mkdir(parents=True)
            make_rpa(d / "steam/game/a.rpa", {"script.rpy": b"label start:\n", "fonts/Fancy-Bold.ttf": b"x"})
            (d / "sdk").mkdir()
            (d / "sdk/renpy.py").write_text(SDK, encoding="utf-8")
            cfg = {"game_dir": "steam", "sdk_dir": "sdk", "workspace": "ws", "cache": "c.jsonl",
                   "glossary": "g.json", "fonts_dir": str(P.ROOT / "assets/fonts"), "build_dir": "build",
                   "llm": {"base_url": "http://127.0.0.1:%d/v1" % srv.server_port, "model": "m"}}
            (d / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
            run = lambda *a: P.main(list(a) + ["--config", str(d / "config.json")])
            run("all")
            tl = d / "ws/game/tl/ukrainian"
            text = (tl / "script.rpy").read_text(encoding="utf-8")
            self.assertIn('e happy "UK Hi, [name]! {b}Bold{/b} \\"quote\\"\\nnext"', text)
            self.assertIn('voice "v/a.ogg"', text)
            self.assertIn('"Cove" "UK Wait (what)?" with vpunch', text)
            self.assertIn('e "Ручний переклад"', text)
            self.assertIn('new "UK Start"', text)
            self.assertIn('new "gui/icon.png"', text)
            compile((tl / "fonts.rpy").read_text().split("translate")[0].replace("init 999 python:", "if 1:"), "f", "exec")
            self.assertIn("fonts/Fancy-Bold.ttf", (tl / "fonts.rpy").read_text())
            names = zipfile.ZipFile(d / "build/ukrainian_patch.zip").namelist()
            self.assertTrue(all(n.startswith("game/tl/ukrainian/") for n in names))
            self.assertIn("game/tl/ukrainian/fonts/OFL.txt", names)
            self.assertFalse((d / "steam/game/tl").exists())
            # second run: nothing is sent again, cache restores a reset file
            n = len(CALLS)
            run("translate")
            (tl / "script.rpy").write_text(TEMPLATE, encoding="utf-8")
            run("translate")
            self.assertEqual(len(CALLS), n)
            self.assertEqual((tl / "script.rpy").read_text(encoding="utf-8").count('"UK '), 3)


    def test_ask_llm_rate_limit_retries(self):
        translated = {"translations": [{"id": "0", "uk": "Привіт"}]}
        response = json.dumps({"choices": [{"message": {"content": json.dumps(translated)}}]}).encode("utf-8")

        def rate_limited():
            return P.urllib.error.HTTPError(
                "http://local", 429, "limited", {"Retry-After": "1"}, io.BytesIO(b"limited"))

        opener = mock.Mock()
        opener.open.side_effect = [rate_limited(), rate_limited(), io.BytesIO(response)]
        cfg = {"retries": 1, "llm": {"base_url": "http://local/v1", "model": "m",
                                     "json_schema": False}}
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.object(P.time, "sleep") as sleep, \
                mock.patch.object(P, "_last_request", 0.0), \
                contextlib.redirect_stdout(io.StringIO()):
            result = P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
        self.assertEqual(result, {"0": "Привіт"})
        self.assertEqual(opener.open.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1.0, 1.0])

    def test_ask_llm_rate_limit_retries_exhausted(self):
        def rate_limited():
            return P.urllib.error.HTTPError(
                "http://local", 429, "limited", {"Retry-After": "1"}, io.BytesIO(b"limited"))

        opener = mock.Mock()
        opener.open.side_effect = [rate_limited(), rate_limited()]
        cfg = {"retries": 1, "llm": {"base_url": "http://local/v1", "model": "m",
                                     "json_schema": False, "rate_limit_retries": 1}}
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.object(P.time, "sleep") as sleep, \
                mock.patch.object(P, "_last_request", 0.0), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
        self.assertEqual(opener.open.call_count, 2)
        sleep.assert_called_once_with(1.0)

    def test_ask_llm_api_key_env(self):
        translated = {"translations": [{"id": "0", "uk": "Привіт"}]}
        response = json.dumps({"choices": [{"message": {"content": json.dumps(translated)}}]}).encode("utf-8")
        opener = mock.Mock()
        opener.open.return_value = io.BytesIO(response)
        cfg = {"retries": 1, "llm": {"base_url": "http://local/v1", "model": "m",
                                     "json_schema": False, "api_key_env": "RENPY_TEST_API_KEY"}}
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.dict(P.os.environ, {"RENPY_TEST_API_KEY": "  secret  "}), \
                mock.patch.object(P, "_last_request", 0.0):
            P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")

        for value in ("", None):
            with self.subTest(value=value):
                empty_opener = mock.Mock()
                env = {} if value is None else {"RENPY_TEST_API_KEY": value}
                with mock.patch.object(P.urllib.request, "build_opener", return_value=empty_opener), \
                        mock.patch.dict(P.os.environ, env, clear=True):
                    with self.assertRaisesRegex(SystemExit, "RENPY_TEST_API_KEY"):
                        P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
                empty_opener.open.assert_not_called()

    def test_ask_llm_min_interval_seconds(self):
        translated = {"translations": [{"id": "0", "uk": "Привіт"}]}
        response = json.dumps({"choices": [{"message": {"content": json.dumps(translated)}}]}).encode("utf-8")
        clock = {"now": 100.0}
        sleeps = []

        def monotonic():
            return clock["now"]

        def sleep(seconds):
            sleeps.append(seconds)
            clock["now"] += seconds

        opener = mock.Mock()
        opener.open.side_effect = lambda *args, **kwargs: io.BytesIO(response)
        cfg = {"retries": 1, "llm": {"base_url": "http://local/v1", "model": "m",
                                     "json_schema": False, "min_interval_seconds": 2}}
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.object(P, "_last_request", 100.0), \
                mock.patch.object(P.time, "monotonic", side_effect=monotonic), \
                mock.patch.object(P.time, "sleep", side_effect=sleep):
            for _ in range(2):
                P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
        self.assertEqual(sleeps, [2.0, 2.0])

        sleeps.clear()
        clock["now"] = 100.0
        cfg["llm"]["min_interval_seconds"] = 0
        with mock.patch.object(P.urllib.request, "build_opener", return_value=opener), \
                mock.patch.object(P, "_last_request", 100.0), \
                mock.patch.object(P.time, "monotonic", side_effect=monotonic), \
                mock.patch.object(P.time, "sleep", side_effect=sleep):
            for _ in range(2):
                P.ask_llm(cfg, "{}", {"lines": [{"id": "0"}]})
        self.assertEqual(sleeps, [])

    def test_strict_ukg_forms(self):
        source = "You imagined it."
        rejected = (
            "{ukg=чол|жін}",
            "{ukg=чол||нейтр}",
            "{ukg=чол|жін|нейтр|зайве}",
            "{ukg=||}",
        )
        for tag in rejected:
            with self.subTest(tag=tag):
                self.assertEqual(len(P.ukg_errors(tag)), 1)
                with self.assertRaisesRegex(ValueError, "некоректний {ukg="):
                    P.restore(tag, source, [])
                self.assertTrue(any("некоректний {ukg=" in error
                                    for error in P.line_errors(source, tag)))
        accepted = "{ukg=чол|жін|нейтр}"
        self.assertEqual(P.ukg_errors(accepted), [])
        P.restore(accepted, source, [])
        self.assertEqual(P.line_errors(source, accepted), [])


if __name__ == "__main__":
    unittest.main()
