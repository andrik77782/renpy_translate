"""Narrow, GPU-free tests for the Mamay handoff wrapper."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import translate_with_mamay as T

FIT_LINE = "W operator (): failed to fit params to free device memory: n_gpu_layers already set by user to 999, abort"
EVAL_LINE = "eval time =  592927.91 ms /   708 tokens (  838.65 ms per token,     1.19 tokens per second)"
TG_LINE = "n_gen =    100, tg =   1.16 t/s, tg_3s =   1.18 t/s"


class TestMamayHandoff(unittest.TestCase):
    def test_netstat_parser_ignores_localized_state_text(self):
        output = (
            "TCP 0.0.0.0:10107 0.0.0.0:0 СЛУХАЄ 6532\n"
            "TCP 127.0.0.1:10107 127.0.0.1:50000 ESTABLISHED 9000\n"
        )
        result = SimpleNamespace(returncode=0, stdout=output)
        with mock.patch.object(T.subprocess, "run", return_value=result):
            self.assertEqual(T.listening_pids(10107), {6532})

    def test_netstat_failure_uses_powershell_fallback(self):
        results = [
            SimpleNamespace(returncode=1, stdout="netstat crashed"),
            SimpleNamespace(returncode=0, stdout="{\"OwningProcess\": 6532}"),
        ]
        with mock.patch.object(T.subprocess, "run", side_effect=results) as run:
            self.assertEqual(T.listening_pids(10107), {6532})
        self.assertEqual(run.call_count, 2)
        command = run.call_args_list[1].args[0]
        self.assertIn("Get-NetTCPConnection -State Listen -LocalPort 10107", command[-1])
        self.assertEqual(run.call_args_list[1].kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(run.call_args_list[1].kwargs["timeout"], 30)

    def test_taskkill_missing_pid_code_uses_fallback(self):
        with mock.patch.object(T.os, "name", "nt"), \
                mock.patch.object(T, "process_alive", return_value=True), \
                mock.patch.object(T.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=128, stdout=None)), \
                mock.patch.object(T, "_terminate_windows_process") as fallback, \
                mock.patch.object(T, "log"):
            T.stop_process_tree(1234)
        fallback.assert_called_once_with(1234)

    def test_taskkill_already_terminated_race_uses_fallback(self):
        output = (
            "ERROR: The process with PID 1234 could not be terminated.\r\n"
            "Reason: There is no running instance of the task."
        )
        with mock.patch.object(T.os, "name", "nt"), \
                mock.patch.object(T, "process_alive", return_value=True), \
                mock.patch.object(T.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=1, stdout=output)), \
                mock.patch.object(T, "_terminate_windows_process") as fallback, \
                mock.patch.object(T, "log"):
            T.stop_process_tree(1234)
        fallback.assert_not_called()

    def test_taskkill_crash_uses_ctypes_fallback(self):
        with mock.patch.object(T.os, "name", "nt"), \
                mock.patch.object(T, "process_alive", return_value=True), \
                mock.patch.object(T.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=3221225794, stdout="crash")), \
                mock.patch.object(T, "_terminate_windows_process") as fallback, \
                mock.patch.object(T, "log"):
            T.stop_process_tree(4321)
        fallback.assert_called_once_with(4321)

    def test_taskkill_no_running_instance_rc255_is_success(self):
        output = "ERROR: There is no running instance of the task."
        with mock.patch.object(T.os, "name", "nt"), \
                mock.patch.object(T, "process_alive", return_value=True), \
                mock.patch.object(T.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=255, stdout=output)) as run, \
                mock.patch.object(T, "_terminate_windows_process") as fallback, \
                mock.patch.object(T, "log"):
            T.stop_process_tree(5896)
        run.assert_called_once()
        fallback.assert_not_called()

    def test_ctypes_error_on_exited_pid_is_success(self):
        with mock.patch.object(T.os, "name", "nt"), \
                mock.patch.object(T, "process_alive", side_effect=[True, True, False]), \
                mock.patch.object(T.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=1, stdout="failed")), \
                mock.patch.object(T, "_terminate_windows_process",
                                  side_effect=OSError(5, "Access is denied")) as fallback, \
                mock.patch.object(T, "log"):
            T.stop_process_tree(5896)
        fallback.assert_called_once_with(5896)

    def test_ctypes_error_on_live_pid_raises(self):
        with mock.patch.object(T.os, "name", "nt"), \
                mock.patch.object(T, "process_alive", return_value=True), \
                mock.patch.object(T.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=1, stdout="failed")), \
                mock.patch.object(T, "_terminate_windows_process",
                                  side_effect=OSError(5, "Access is denied")), \
                mock.patch.object(T, "log"):
            with self.assertRaisesRegex(RuntimeError, "ctypes fallback failed"):
                T.stop_process_tree(5896)

    def test_already_exited_pid_skips_taskkill_and_ctypes(self):
        with mock.patch.object(T.os, "name", "nt"), \
                mock.patch.object(T, "process_alive", return_value=False), \
                mock.patch.object(T.subprocess, "run") as run, \
                mock.patch.object(T, "_terminate_windows_process") as fallback, \
                mock.patch.object(T, "log"):
            T.stop_process_tree(5896)
        run.assert_not_called()
        fallback.assert_not_called()

    def test_posix_stop_uses_sigkill(self):
        with mock.patch.object(T.os, "name", "posix"), \
                mock.patch.object(T.os, "kill") as kill:
            T.stop_process_tree(4321)
        kill.assert_called_once_with(4321, getattr(T.signal, "SIGKILL", 9))

    def test_temp_config_and_pipeline_args(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = {
                "sdk_dir": "sdk",
                "workspace": "ws",
                "llm": {"base_url": "http://old/v1", "model": "old", "temperature": 0.7},
                "mamay": {
                    "gguf": "models/mamay.gguf",
                    "base_url": "http://127.0.0.1:10108/v1",
                    "request_timeout": 1800,
                },
            }
            cfg = T.absolutize_config(raw, root)
            with mock.patch.object(T, "ROOT", root):
                temp = T.make_temp_config(cfg, "reported-mamay-id")
                data = json.loads(temp.read_text(encoding="utf-8"))
                self.assertEqual(data["llm"]["model"], "reported-mamay-id")
                self.assertEqual(data["llm"]["base_url"], "http://127.0.0.1:10108/v1")
                self.assertFalse(data["llm"]["json_schema"])
                self.assertEqual(data["llm"]["extra_body"], {})
                self.assertEqual(data["llm"]["timeout"], 1800)
                self.assertEqual(data["workspace"], str((root / "ws").resolve()))
                self.assertEqual(data["mamay"]["gguf"], str((root / "models/mamay.gguf").resolve()))
                self.assertEqual(cfg["llm"], raw["llm"])
                temp.unlink()

                raw["mamay"]["json_schema"] = True
                cfg = T.absolutize_config(raw, root)
                temp = T.make_temp_config(cfg, "reported-mamay-id")
                data = json.loads(temp.read_text(encoding="utf-8"))
                self.assertTrue(data["llm"]["json_schema"])
                temp.unlink()

                raw["mamay"]["json_schema"] = "false"
                cfg = T.absolutize_config(raw, root)
                with self.assertRaisesRegex(ValueError, "mamay.json_schema"):
                    T.make_temp_config(cfg, "reported-mamay-id")

        _config, args = T.parse_cli([])
        self.assertEqual(args, ["translate", "--only", "Step 1/*", "--limit", "200"])
        _config, args = T.parse_cli(["translate", "--only", "Step 2/*", "--limit", "3", "--force"])
        command = T.pipeline_command("python", args, "temp.json")
        self.assertEqual(command[2:-2], args)
        self.assertEqual(command[-2:], ["--config", "temp.json"])

    def test_nested_server_tree_kills_root_and_waits_for_whole_tree(self):
        model = r"C:\local_models\mistral nano-basalt\NemoChonk-Nano-95B-A7B-Uncensored-MXFP4-MTP.basalt"
        original = {
            "port": 10107, "host": "127.0.0.1", "model": model,
            "stop_timeout": 1, "vram_timeout": 1,
        }
        processes = [
            {"ProcessId": 6532, "ParentProcessId": 16756, "Name": "basalt.exe",
             "CommandLine": r".\bin\basalt.exe serve \"" + model + r"\" --port 10107"},
            {"ProcessId": 14224, "ParentProcessId": 6532, "Name": "python.exe",
             "CommandLine": r"C:\basalt090\.venv\python.exe -m serve.server --model \"" + model + r"\" --port 10107"},
            {"ProcessId": 15608, "ParentProcessId": 14224, "Name": "python.exe",
             "CommandLine": r"C:\python.exe -m serve.server --model \"" + model + r"\" --port 10107"},
            {"ProcessId": 20132, "ParentProcessId": 15608, "Name": "basalt.exe",
             "CommandLine": r"C:\basalt090\bin\basalt.exe --serve --model \"" + model + r"\""},
            # These must not become kill candidates merely because they are nearby.
            {"ProcessId": 999, "ParentProcessId": 4, "Name": "python.exe",
             "CommandLine": "python -m unrelated.server"},
            {"ProcessId": 16756, "ParentProcessId": 4, "Name": "cmd.exe",
             "CommandLine": "cmd.exe /c launcher.bat 10107"},
        ]
        with mock.patch.object(T, "listening_pids", return_value={15608}), \
                mock.patch.object(T, "read_processes", side_effect=[processes, []]), \
                mock.patch.object(T, "stop_process_tree") as kill, \
                mock.patch.object(T, "wait_for_port_free") as port_free, \
                mock.patch.object(T, "wait_for_vram_release") as vram_free, \
                mock.patch.object(T, "log"):
            stopped = T.stop_original_server(original)
        kill.assert_called_once_with(6532)
        port_free.assert_called_once_with("127.0.0.1", 10107, 1)
        self.assertEqual(set(vram_free.call_args[0][0]), {6532, 14224, 15608, 20132})
        self.assertNotIn(999, stopped)
        self.assertNotIn(16756, stopped)

    def test_stop_original_server_kills_surviving_orphan(self):
        model = r"C:\models\nemo.basalt"
        original = {"port": 10107, "host": "127.0.0.1", "model": model}
        initial = [
            {"ProcessId": 100, "ParentProcessId": 4, "Name": "basalt.exe",
             "CommandLine": r"basalt.exe serve \"" + model + r"\" --port 10107"},
            {"ProcessId": 101, "ParentProcessId": 100, "Name": "python.exe",
             "CommandLine": r"python.exe -m serve.server --model \"" + model + r"\" --port 10107"},
            {"ProcessId": 102, "ParentProcessId": 101, "Name": "python.exe",
             "CommandLine": "python.exe orphan-worker"},
        ]
        survivors = [initial[2], {
            "ProcessId": 999, "ParentProcessId": 4, "Name": "python.exe",
            "CommandLine": "python.exe unrelated",
        }]
        with mock.patch.object(T, "listening_pids", return_value={101}), \
                mock.patch.object(T, "read_processes",
                                  side_effect=[initial, survivors, [survivors[1]]]), \
                mock.patch.object(T, "process_alive", return_value=True), \
                mock.patch.object(T, "stop_process_tree") as kill, \
                mock.patch.object(T, "wait_for_port_free"), \
                mock.patch.object(T, "wait_for_vram_release"), \
                mock.patch.object(T, "log"):
            stopped = T.stop_original_server(original)
        self.assertEqual(kill.call_args_list, [mock.call(100), mock.call(102)])
        self.assertEqual(stopped, [100, 101, 102])

    def test_stop_original_server_ignores_exited_survivor_snapshot(self):
        model = r"C:\models\nemo.basalt"
        original = {"port": 10107, "host": "127.0.0.1", "model": model}
        initial = [
            {"ProcessId": 100, "ParentProcessId": 4, "Name": "basalt.exe",
             "CommandLine": r"basalt.exe serve \"" + model + r"\" --port 10107"},
            {"ProcessId": 101, "ParentProcessId": 100, "Name": "python.exe",
             "CommandLine": r"python.exe -m serve.server --model \"" + model + r"\" --port 10107"},
            {"ProcessId": 102, "ParentProcessId": 101, "Name": "python.exe",
             "CommandLine": "python.exe exited-worker"},
            {"ProcessId": 103, "ParentProcessId": 101, "Name": "python.exe",
             "CommandLine": "python.exe live-worker"},
        ]
        current = [initial[2], initial[3], {
            "ProcessId": 999, "ParentProcessId": 4, "Name": "python.exe",
            "CommandLine": "python.exe unrelated",
        }]
        with mock.patch.object(T, "listening_pids", return_value={101}), \
                mock.patch.object(T, "read_processes", side_effect=[initial, current]), \
                mock.patch.object(T, "process_alive", side_effect=lambda pid: pid != 102), \
                mock.patch.object(T, "stop_process_tree") as kill, \
                mock.patch.object(T, "wait_for_port_free"), \
                mock.patch.object(T, "wait_for_vram_release"), \
                mock.patch.object(T, "log"):
            stopped = T.stop_original_server(original)
        self.assertEqual(kill.call_args_list, [mock.call(100), mock.call(103)])
        self.assertEqual(stopped, [100, 101, 102, 103])

    def test_vram_preflight_checks_gguf_and_fails_before_handoff(self):
        with tempfile.TemporaryDirectory() as directory:
            gguf = Path(directory) / "mamay.gguf"
            gguf.write_bytes(b"x" * 20)
            mamay = {"gpu_layers": 999, "gguf": str(gguf)}
            with mock.patch.object(T, "gpu_memory_total_bytes", return_value=16):
                with self.assertRaisesRegex(RuntimeError, "larger than total GPU memory"):
                    T.check_mamay_vram(mamay)

        cfg = {"mamay": {"gpu_layers": 999, "gguf": "not-needed.gguf"}}
        with mock.patch.object(T, "read_config", return_value=cfg), \
                mock.patch.object(T, "check_mamay_vram",
                                  side_effect=RuntimeError("insufficient VRAM")) as check, \
                mock.patch.object(T, "stop_original_server") as stop, \
                mock.patch.object(T, "restore_original") as restore, \
                mock.patch.object(T, "log"):
            self.assertEqual(T.run_handoff("config.json", []), 1)
        check.assert_called_once_with(cfg["mamay"])
        stop.assert_not_called()
        restore.assert_not_called()

    def test_gpu_memory_total_aggregates_all_devices(self):
        result = SimpleNamespace(returncode=0, stdout="16384\n8192\n")
        with mock.patch.object(T.subprocess, "run", return_value=result) as run:
            self.assertEqual(T.gpu_memory_total_bytes(), 24 * 1024 ** 3)
        self.assertEqual(run.call_args.args[0], [
            "nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits",
        ])
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def _run_handoff_case(self, run_kwargs, stop_kwargs=None, restore_kwargs=None, server_log="",
                          original_stop_kwargs=None, ensure_kwargs=None):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory) / "temp-config.json"
            temp.write_text("{}", encoding="utf-8")
            cfg = {
                "llm": {"model": "nemochonk-original"},
                "sdk_dir": "sdk",
                "mamay": {
                    "base_url": "http://127.0.0.1:10108/v1",
                    "host": "127.0.0.1", "port": 10108, "alias": "mamay",
                    "startup_timeout": 1, "smoke_timeout": 1,
                    "request_timeout": 1800, "pipeline_timeout": 1234, "stop_timeout": 1,
                    "original": {
                        "port": 10107, "host": "127.0.0.1",
                        "base_url": "http://127.0.0.1:10107/v1", "model": "original.basalt",
                    },
                },
            }
            process = SimpleNamespace(pid=123)

            def stop_original(_original, state):
                state["killed"] = True
                return [6532]

            original_stop_kwargs = original_stop_kwargs or {"side_effect": stop_original}
            with mock.patch.object(T, "read_config", return_value=cfg), \
                    mock.patch.object(T, "stop_original_server",
                                      **original_stop_kwargs) as stop_original_server, \
                    mock.patch.object(T, "ensure_port_available", **(ensure_kwargs or {})), \
                    mock.patch.object(T, "start_mamay", return_value=(process, 0)), \
                    mock.patch.object(T, "read_server_log", return_value=server_log), \
                    mock.patch.object(T, "wait_for_server", return_value={"data": [{"id": "mamay"}]}), \
                    mock.patch.object(T, "smoke_chat", return_value="OK"), \
                    mock.patch.object(T, "make_temp_config", return_value=temp), \
                    mock.patch.object(T, "sdk_python", return_value="python"), \
                    mock.patch.object(T, "stop_mamay", **(stop_kwargs or {})) as stop_mamay, \
                    mock.patch.object(T, "restore_original", **(restore_kwargs or {})) as restore, \
                    mock.patch.object(T, "log") as log, \
                    mock.patch.object(T, "run_pipeline", **run_kwargs) as run:
                code = T.run_handoff("config.json", T.DEFAULT_PIPELINE_ARGS)
                if run.call_count:
                    self.assertEqual(run.call_args[0][1], 1234)
                    self.assertEqual(run.call_args[0][2], 1)
                temp_exists = temp.exists()
            return code, stop_mamay.call_count, restore.call_count, run.call_count, temp_exists, log

    def test_restore_on_success_failure_interrupt_and_timeout(self):
        cases = [
            ({"return_value": 0}, 0),
            ({"return_value": 7}, 7),
            ({"side_effect": KeyboardInterrupt()}, 130),
            ({"side_effect": T.PipelineTimeoutError("timeout")}, 124),
        ]
        for run_kwargs, expected in cases:
            with self.subTest(expected=expected):
                code, stopped, restored, ran, temp_exists, _log = self._run_handoff_case(run_kwargs)
                self.assertEqual(code, expected)
                self.assertEqual(stopped, 1)
                self.assertEqual(restored, 1)
                self.assertEqual(ran, 1)
                self.assertFalse(temp_exists)

    def test_restore_runs_only_after_original_server_kill_started(self):
        no_server = self._run_handoff_case(
            {"return_value": 0}, original_stop_kwargs={"return_value": []})
        self.assertEqual(no_server[2], 0)

        stop_failed = self._run_handoff_case(
            {"return_value": 0},
            original_stop_kwargs={"side_effect": OSError("inspection failed")})
        self.assertEqual(stop_failed[0], 1)
        self.assertEqual(stop_failed[2], 0)

        def killed_then_port_check_fails(_original, state):
            state["killed"] = True
            return [6532]

        killed = self._run_handoff_case(
            {"return_value": 0},
            original_stop_kwargs={"side_effect": killed_then_port_check_fails},
            ensure_kwargs={"side_effect": RuntimeError("port timeout")})
        self.assertEqual(killed[0], 1)
        self.assertEqual(killed[2], 1)

    def test_keyboard_interrupt_during_temp_cleanup_still_restores_server(self):
        unlink = Path.unlink

        def interrupt_temp_config(path, *args, **kwargs):
            if path.name == "temp-config.json":
                raise KeyboardInterrupt("synthetic cleanup interrupt")
            return unlink(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", new=interrupt_temp_config), \
                mock.patch.object(T.signal, "signal", wraps=T.signal.signal) as signal_call:
            code, stopped, restored, ran, temp_exists, _log = self._run_handoff_case(
                {"return_value": 0})
        self.assertEqual(code, 130)
        self.assertEqual((stopped, restored, ran), (1, 1, 1))
        self.assertTrue(temp_exists)
        signal_call.assert_any_call(T.signal.SIGINT, T.signal.SIG_IGN)

    def test_pipeline_timeout_stops_process_tree(self):
        process = mock.Mock()
        process.pid = 4242
        process.wait.side_effect = [
            subprocess.TimeoutExpired(cmd=["pipeline"], timeout=0.01), 0,
        ]
        with mock.patch.object(T.subprocess, "Popen", return_value=process) as popen, \
                mock.patch.object(T, "stop_process_tree") as kill, \
                mock.patch.object(T, "log"):
            with self.assertRaises(T.PipelineTimeoutError):
                T.run_pipeline(["python", "pipeline.py"], 0.01, 2)
        kill.assert_called_once_with(4242)
        self.assertEqual(process.wait.call_args_list, [
            mock.call(timeout=0.01), mock.call(timeout=2),
        ])
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_pipeline_keyboard_interrupt_stops_process_tree(self):
        process = mock.Mock()
        process.pid = 4243
        process.wait.side_effect = [KeyboardInterrupt(), 0]
        with mock.patch.object(T.subprocess, "Popen", return_value=process), \
                mock.patch.object(T, "stop_process_tree") as kill, \
                mock.patch.object(T, "log"):
            with self.assertRaises(KeyboardInterrupt):
                T.run_pipeline(["python", "pipeline.py"], 1, 3)
        kill.assert_called_once_with(4243)
        self.assertEqual(process.wait.call_args_list, [
            mock.call(timeout=1.0), mock.call(timeout=3),
        ])

    def test_cleanup_and_restore_tracebacks_preserve_pipeline_failure(self):
        code, stopped, restored, ran, temp_exists, log = self._run_handoff_case(
            {"return_value": 7},
            {"side_effect": OSError(22, "Invalid argument")},
            {"side_effect": OSError(22, "Invalid argument")},
        )
        self.assertEqual(code, 7)
        self.assertEqual((stopped, restored, ran), (1, 1, 1))
        self.assertFalse(temp_exists)
        messages = "\n".join(str(call.args[0]) for call in log.call_args_list)
        self.assertIn("pipeline exited with code 7", messages)
        self.assertIn("Mamay cleanup failed:", messages)
        self.assertIn("restore failed:", messages)
        self.assertGreaterEqual(messages.count("Traceback"), 2)
        self.assertIn("Invalid argument", messages)

    def test_restore_launcher_opens_visible_console_with_nul_stdin(self):
        with tempfile.TemporaryDirectory() as directory:
            launcher = Path(directory) / "restore.bat"
            launcher.write_text("@echo off\r\npause\r\n", encoding="utf-8")
            process = mock.Mock()
            with mock.patch.object(T.os, "name", "nt"), \
                    mock.patch.object(T.subprocess, "Popen", return_value=process) as popen, \
                    mock.patch.object(T.subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, create=True):
                result = T.start_restore_launcher(launcher)
            self.assertIs(result, process)
            command = popen.call_args.args[0]
            kwargs = popen.call_args.kwargs
            self.assertEqual(
                command, 'cmd.exe /c start "" cmd.exe /c ""%s" < nul"' % str(launcher))
            self.assertNotIn("/MIN", command.upper())
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            self.assertEqual(kwargs["creationflags"], 0x200)
            self.assertFalse(kwargs["creationflags"] & getattr(
                T.subprocess, "CREATE_NO_WINDOW", 0x08000000))
            self.assertNotIn("startupinfo", kwargs)
            self.assertTrue(kwargs["close_fds"])
            process.wait.assert_not_called()

    def test_restore_launcher_posix_behavior_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            launcher = Path(directory) / "restore.sh"
            launcher.write_text("#!/bin/sh\n", encoding="utf-8")
            process = mock.Mock()
            with mock.patch.object(T.os, "name", "posix"), \
                    mock.patch.object(T.subprocess, "Popen", return_value=process) as popen:
                result = T.start_restore_launcher(launcher)
            self.assertIs(result, process)
            self.assertEqual(popen.call_args.args[0], [str(launcher)])
            kwargs = popen.call_args.kwargs
            self.assertEqual(kwargs["cwd"], str(launcher.parent))
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
            self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
            self.assertTrue(kwargs["start_new_session"])
            self.assertTrue(kwargs["close_fds"])

    def test_restore_original_verifies_health_models_and_model(self):
        with tempfile.TemporaryDirectory() as directory:
            launcher = Path(directory) / "restore.bat"
            launcher.write_text("@echo off\r", encoding="utf-8")
            mamay = {
                "restore_launcher": str(launcher),
                "original": {
                    "base_url": "http://127.0.0.1:10107/v1",
                    "host": "127.0.0.1", "port": 10107,
                    "model": "original.basalt", "startup_timeout": 9,
                },
            }
            with mock.patch.object(T, "wait_for_port_free") as port_free, \
                    mock.patch.object(T, "start_restore_launcher") as start, \
                    mock.patch.object(T, "wait_for_server", return_value={
                        "data": [{"id": "NemoChonk-original"}]
                    }) as wait, \
                    mock.patch.object(T, "log"):
                T.restore_original({"llm": {"model": "nemochonk-original"}}, mamay)
            port_free.assert_called_once_with("127.0.0.1", 10107, 10)
            start.assert_called_once_with(launcher)
            wait.assert_called_once_with("http://127.0.0.1:10107/v1", 9)

    def test_restore_original_does_not_launch_when_port_is_occupied(self):
        with tempfile.TemporaryDirectory() as directory:
            launcher = Path(directory) / "restore.bat"
            launcher.write_text("@echo off\r", encoding="utf-8")
            mamay = {
                "restore_launcher": str(launcher),
                "original": {
                    "base_url": "http://127.0.0.1:10107/v1",
                    "host": "127.0.0.1", "port": 10107,
                },
            }
            with mock.patch.object(T, "wait_for_port_free",
                                  side_effect=RuntimeError("port 10107 is still occupied")), \
                    mock.patch.object(T, "start_restore_launcher") as start, \
                    mock.patch.object(T, "wait_for_server") as wait:
                with self.assertRaisesRegex(RuntimeError, "port 10107 is still occupied"):
                    T.restore_original({}, mamay)
            start.assert_not_called()
            wait.assert_not_called()

    def test_restore_original_waits_for_model_ready(self):
        with tempfile.TemporaryDirectory() as directory:
            launcher = Path(directory) / "restore.bat"
            launcher.write_text("@echo off\r", encoding="utf-8")
            mamay = {
                "restore_launcher": str(launcher),
                "original": {
                    "base_url": "http://127.0.0.1:10107/v1",
                    "host": "127.0.0.1", "port": 10107,
                    "model": "original.basalt", "startup_timeout": 2,
                },
            }
            initial = {"data": [{"id": "NemoChonk-original", "status": {"value": "loading"}}]}
            loaded = {"data": [{"id": "NemoChonk-original", "status": {"value": "loaded"}}]}
            clock = [0.0]
            with mock.patch.object(T, "wait_for_port_free"), \
                    mock.patch.object(T, "start_restore_launcher"), \
                    mock.patch.object(T, "wait_for_server", return_value=initial), \
                    mock.patch.object(T, "request_json", return_value=loaded) as request, \
                    mock.patch.object(T.time, "monotonic", side_effect=lambda: clock[0]), \
                    mock.patch.object(T.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)), \
                    mock.patch.object(T, "log"):
                T.restore_original({"llm": {"model": "nemochonk-original"}}, mamay)
            request.assert_called_once()

    def test_restore_original_rejects_eternal_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            launcher = Path(directory) / "restore.bat"
            launcher.write_text("@echo off\r", encoding="utf-8")
            mamay = {
                "restore_launcher": str(launcher),
                "original": {
                    "base_url": "http://127.0.0.1:10107/v1",
                    "host": "127.0.0.1", "port": 10107,
                    "model": "original.basalt", "startup_timeout": 1,
                },
            }
            loading = {"data": [{"id": "NemoChonk-original", "status": {"value": "loading"}}]}
            clock = [0.0]
            with mock.patch.object(T, "wait_for_port_free"), \
                    mock.patch.object(T, "start_restore_launcher"), \
                    mock.patch.object(T, "wait_for_server", return_value=loading), \
                    mock.patch.object(T, "request_json", return_value=loading), \
                    mock.patch.object(T.time, "monotonic", side_effect=lambda: clock[0]), \
                    mock.patch.object(T.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)), \
                    mock.patch.object(T, "log"):
                with self.assertRaisesRegex(RuntimeError, "restored server is still loading"):
                    T.restore_original({"llm": {"model": "nemochonk-original"}}, mamay)


    def test_server_log_offset_and_fit_problem(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log_file = root / "logs" / "mamay_server.log"
            log_file.parent.mkdir(parents=True)
            old = b"old server output\n"
            log_file.write_bytes(old)
            appended = (FIT_LINE + "\n").encode("utf-8")
            mamay = {
                "llama_server": "llama-server.exe", "gguf": "mamay.gguf",
                "context": 32768, "gpu_layers": 999, "host": "127.0.0.1",
                "port": 10108, "alias": "mamay", "parallel": 1,
            }
            with mock.patch.object(T, "ROOT", root), \
                    mock.patch.object(T, "log"), \
                    mock.patch.object(T.subprocess, "Popen", return_value="process") as popen:
                process, offset = T.start_mamay(mamay)
                self.assertEqual(process, "process")
                self.assertEqual(offset, len(old))
                with log_file.open("ab") as stream:
                    stream.write(appended)
                self.assertEqual(T.read_server_log(offset), appended.decode("utf-8"))
            popen.assert_called_once()
            self.assertEqual(T.mamay_fit_problem(appended.decode("utf-8")), FIT_LINE)
            self.assertIsNone(T.mamay_fit_problem(
                "server ready\nn_gpu_layers already set by user to 999\n"))

    def test_fit_and_speed_parsers(self):
        self.assertEqual(T.mamay_fit_problem(FIT_LINE), FIT_LINE)
        abort_only = "W operator (): n_gpu_layers already set by user to 999, abort"
        self.assertEqual(T.mamay_fit_problem(abort_only), abort_only)
        self.assertIsNone(T.mamay_fit_problem("healthy server output"))
        self.assertAlmostEqual(T.last_eval_tokens_per_second(EVAL_LINE), 1.19)
        self.assertAlmostEqual(T.last_eval_tokens_per_second(TG_LINE), 1.16)
        self.assertAlmostEqual(T.last_eval_tokens_per_second("tg = 28.5 t/s"), 28.5)
        self.assertIsNone(T.last_eval_tokens_per_second(""))
        self.assertAlmostEqual(
            T.last_eval_tokens_per_second(EVAL_LINE + "\n" + "tg = 28.5 t/s"), 28.5)

    def test_fit_guardrail_skips_pipeline_and_restores(self):
        with mock.patch.object(T.subprocess, "Popen") as popen:
            code, stopped, restored, ran, _temp_exists, log = self._run_handoff_case(
                {"return_value": 0}, server_log=FIT_LINE)
        self.assertNotEqual(code, 0)
        self.assertEqual((stopped, restored, ran), (1, 1, 0))
        popen.assert_not_called()
        messages = "\n".join(str(call.args[0]) for call in log.call_args_list)
        self.assertIn(FIT_LINE, messages)
        self.assertIn("gpu_layers", messages)
        self.assertIn("context", messages)
        self.assertIn("GGUF", messages)

    def test_speed_guardrail_skips_pipeline_and_restores(self):
        code, stopped, restored, ran, _temp_exists, log = self._run_handoff_case(
            {"return_value": 0}, server_log=EVAL_LINE)
        self.assertNotEqual(code, 0)
        self.assertEqual((stopped, restored, ran), (1, 1, 0))
        messages = "\n".join(str(call.args[0]) for call in log.call_args_list)
        self.assertIn("tps=1.19", messages)
        self.assertIn("min_tokens_per_second=5.0", messages)

    def test_missing_speed_only_logs_warning(self):
        code, stopped, restored, ran, _temp_exists, log = self._run_handoff_case(
            {"return_value": 0})
        self.assertEqual(code, 0)
        self.assertEqual((stopped, restored, ran), (1, 1, 1))
        messages = "\n".join(str(call.args[0]) for call in log.call_args_list)
        self.assertIn("WARNING: Mamay tokens per second not found", messages)

    def test_log_survives_broken_stdout(self):
        class BrokenStdout:
            def write(self, _text):
                raise OSError(22, "Invalid argument")

            def flush(self):
                raise OSError(22, "Invalid argument")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(T, "ROOT", root), \
                    mock.patch.object(T.sys, "stdout", BrokenStdout()):
                T.log("broken stdout probe")
            contents = (root / "logs" / "mamay_handoff.log").read_text(encoding="utf-8")
            self.assertIn("broken stdout probe", contents)

    def test_open_child_log_uses_temporary_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(T, "ROOT", root):
                with T.open_child_log() as stream:
                    self.assertFalse(stream.closed)
                    self.assertEqual(
                        Path(stream.name).resolve(),
                        (root / "logs" / "mamay_handoff.log").resolve(),
                    )
                    stream.write("child output\n")
                contents = (root / "logs" / "mamay_handoff.log").read_text(encoding="utf-8")
                self.assertEqual(contents, "child output\n")

    def test_popen_children_have_explicit_stdio(self):
        process = mock.Mock()
        process.wait.return_value = 0
        mamay = {
            "llama_server": "llama-server.exe", "gguf": "mamay.gguf",
            "context": 32768, "gpu_layers": 999, "host": "127.0.0.1",
            "port": 10108, "alias": "mamay", "parallel": 1,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(T, "ROOT", root), \
                    mock.patch.object(T.subprocess, "Popen", return_value=process) as popen, \
                    mock.patch.object(T, "log"):
                self.assertEqual(T.run_pipeline(["python", "pipeline.py"], 1), 0)
                kwargs = popen.call_args.kwargs
                self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
                self.assertIs(kwargs["stdout"], kwargs["stderr"])
                self.assertTrue(kwargs["close_fds"])
                self.assertEqual(Path(kwargs["stdout"].name).parent, root / "logs")

                popen.reset_mock()
                popen.return_value = "server"
                self.assertEqual(T.start_mamay(mamay)[0], "server")
                kwargs = popen.call_args.kwargs
                self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
                self.assertIs(kwargs["stdout"], kwargs["stderr"])
                self.assertTrue(kwargs["close_fds"])

    def test_stop_mamay_inspection_failure_still_kills_known_pid(self):
        process = SimpleNamespace(pid=123)
        mamay = {"port": 10108, "host": "127.0.0.1", "stop_timeout": 1}
        with mock.patch.object(T, "listening_pids", side_effect=OSError(22, "Invalid argument")), \
                mock.patch.object(T, "stop_process_tree") as kill, \
                mock.patch.object(T, "wait_for_port_free"), \
                mock.patch.object(T, "log"):
            with self.assertRaisesRegex(RuntimeError, "Mamay cleanup inspection"):
                T.stop_mamay(process, mamay)
        kill.assert_called_once_with(123)


if __name__ == "__main__":
    unittest.main()
