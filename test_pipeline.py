"""End-to-end test with a fake game, fake Ren'Py SDK and fake LLM. python test_pipeline.py"""
import json, pickle, tempfile, threading, unittest, zipfile, zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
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
        body = P.GENDER_RPY.split("\n", 1)[1]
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

    def test_all(self):
        srv = HTTPServer(("127.0.0.1", 0), LLM)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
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
        srv.shutdown()


if __name__ == "__main__":
    unittest.main()
