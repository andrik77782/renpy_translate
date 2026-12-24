"""GPU-free tests for the Gemini model-pool wrapper."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import translate_gemini_pool as G


class TestGeminiPool(unittest.TestCase):
    def base_config(self, models=("first", "second")):
        return {
            "api_key": "root-secret",
            "batch_size": 20,
            "llm": {
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "model": "old-model",
                "temperature": 0.8,
            },
            "gemini_pool": {"models": list(models)},
        }

    def write_config(self, root, models=("first", "second")):
        path = root / "pool-config.json"
        path.write_text(json.dumps(self.base_config(models)), encoding="utf-8")
        return path

    def test_parse_cli_forwards_translate_arguments(self):
        config, args = G.parse_cli([
            "--config", "pool.json", "translate", "--only", "Step 1/*",
            "--limit", "2", "--force",
        ])
        self.assertEqual(config, Path("pool.json").resolve())
        self.assertEqual(args, ["--only", "Step 1/*", "--limit", "2", "--force"])

    def test_temp_config_inherits_key_and_applies_overlays(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = self.base_config()
            pool = {
                "batch_size": 7,
                "min_interval_seconds": 1.5,
                "rate_limit_wait": 12,
                "rate_limit_retries": 2,
                "temperature": 0.2,
                "extra_body": {"reasoning_effort": "low"},
                "timeout": 90,
            }
            path = G.make_temp_config(base, root, "chosen-model", 0, pool)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["llm"]["model"], "chosen-model")
            self.assertEqual(data["llm"]["api_key"], "root-secret")
            self.assertEqual(data["llm"]["base_url"], base["llm"]["base_url"])
            self.assertEqual(data["batch_size"], 7)
            self.assertEqual(data["llm"]["batch_size"], 7)
            self.assertEqual(data["llm"]["min_interval_seconds"], 1.5)
            self.assertEqual(data["llm"]["rate_limit_wait"], 12)
            self.assertEqual(data["llm"]["rate_limit_retries"], 2)
            self.assertEqual(data["llm"]["temperature"], 0.2)
            self.assertEqual(data["llm"]["extra_body"], {"reasoning_effort": "low"})
            self.assertEqual(data["llm"]["timeout"], 90)
            self.assertEqual(base["llm"]["model"], "old-model")
            path.unlink()

    def test_pool_switches_after_daily_quota_and_cleans_configs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self.write_config(root)
            models = []
            commands = []

            def fake_run(command, **_kwargs):
                commands.append(command)
                temp = Path(command[command.index("--config") + 1])
                data = json.loads(temp.read_text(encoding="utf-8"))
                models.append(data["llm"]["model"])
                if len(models) == 1:
                    return SimpleNamespace(
                        returncode=1, stdout="",
                        stderr="ПОМИЛКА: денна квота API вичерпана (модель first)")
                return SimpleNamespace(returncode=0, stdout="translate: готово", stderr="")

            output = io.StringIO()
            with mock.patch.object(G.subprocess, "run", side_effect=fake_run) as run, \
                    contextlib.redirect_stdout(output):
                code = G.run_pool(config, ["--only", "Step 1/*", "--limit", "2"], root=root)
            self.assertEqual(code, 0)
            self.assertEqual(models, ["first", "second"])
            self.assertEqual(run.call_count, 2)
            self.assertEqual(list(root.glob(".mamay-config-pool-*.json")), [])
            self.assertIn("--limit", commands[0])
            self.assertIn("Step 1/*", commands[0])
            log = (root / "logs" / "gemini_pool.log").read_text(encoding="utf-8")
            self.assertIn("денна квота API вичерпана", log)
            self.assertIn("second", log)
            self.assertIn("first: exit 1", output.getvalue())

    def test_pool_stops_after_first_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self.write_config(root)
            result = SimpleNamespace(returncode=0, stdout="done", stderr="")
            with mock.patch.object(G.subprocess, "run", return_value=result) as run, \
                    contextlib.redirect_stdout(io.StringIO()):
                code = G.run_pool(config, [], root=root)
            self.assertEqual(code, 0)
            run.assert_called_once()
            self.assertEqual(list(root.glob(".mamay-config-pool-*.json")), [])

    def test_pool_returns_two_after_all_models_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self.write_config(root)
            results = [
                SimpleNamespace(returncode=1, stdout="", stderr="денна квота API вичерпана"),
                SimpleNamespace(returncode=3, stdout="bad translation", stderr=""),
            ]
            output = io.StringIO()
            with mock.patch.object(G.subprocess, "run", side_effect=results) as run, \
                    contextlib.redirect_stdout(output):
                code = G.run_pool(config, [], root=root)
            self.assertEqual(code, 2)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(list(root.glob(".mamay-config-pool-*.json")), [])
            self.assertIn("Усі моделі вичерпано", output.getvalue())
            self.assertIn("second: exit 3", output.getvalue())


if __name__ == "__main__":
    unittest.main()