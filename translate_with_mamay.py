"""Run the Ren'Py pipeline with Mamay and restore the previous LLM server.

Python 3.9+ standard library only.  With no arguments the wrapper runs the
requested Step 1 translation; any pipeline arguments are passed through.
"""
import argparse
import copy
import ctypes
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config.json"
DEFAULT_PIPELINE_ARGS = ["translate", "--only", "Step 1/*", "--limit", "200"]
DEFAULT_PIPELINE_TIMEOUT = 21600


class PipelineTimeoutError(RuntimeError):
    """The pipeline exceeded its own deadline; its process tree was cleaned up."""


CONFIG_PATH_KEYS = (
    "game_dir", "sdk_dir", "unrpyc", "workspace", "cache", "glossary",
    "fonts_dir", "build_dir", "test_game_dir", "python",
)


def open_child_log():
    """Open the shared handoff log for explicit child-process stdio."""
    path = ROOT / "logs" / "mamay_handoff.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.open("a", encoding="utf-8")


def log(message):
    """Write a concise, timestamped handoff log and echo it to the console."""
    line = "%s %s" % (datetime.now().isoformat(timespec="seconds"), message)
    try:
        with open_child_log() as stream:
            stream.write(line + "\n")
    except OSError:
        pass
    try:
        print(line, flush=True)
    except Exception:
        # A closed parent console/pipe must not abort cleanup or restore.
        pass


def _absolute(base, value):
    path = Path(value)
    return path if path.is_absolute() else (base / path).resolve()


def _basename(value):
    return re.split(r"[\\/]", str(value or ""))[-1].lower()


def absolutize_config(cfg, base):
    """Make every path used by pipeline.py independent of the temp file location."""
    result = copy.deepcopy(cfg)
    for key in CONFIG_PATH_KEYS:
        if result.get(key):
            result[key] = str(_absolute(base, result[key]))
    mamay = result.get("mamay")
    if isinstance(mamay, dict):
        for key in ("gguf", "llama_server", "restore_launcher", "python"):
            if mamay.get(key):
                mamay[key] = str(_absolute(base, mamay[key]))
        original = mamay.get("original")
        if isinstance(original, dict) and original.get("model"):
            original["model"] = str(_absolute(base, original["model"]))
    return result


def read_config(path):
    path = Path(path).resolve()
    return absolutize_config(json.loads(path.read_text(encoding="utf-8-sig")), path.parent)


def parse_cli(argv=None):
    """Return (wrapper config, pipeline args), defaulting to the requested run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="wrapper config.json")
    parser.add_argument("pipeline_args", nargs=argparse.REMAINDER)
    namespace = parser.parse_args(argv)
    config_path = Path(namespace.config).resolve()
    args = list(namespace.pipeline_args)
    # A pipeline --config belongs to the wrapper too: the temporary config must
    # be the one passed to pipeline.py, never a second competing option.
    cleaned = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--config":
            if i + 1 >= len(args):
                parser.error("--config needs a value")
            config_path = Path(args[i + 1]).resolve()
            i += 2
            continue
        if arg.startswith("--config="):
            config_path = Path(arg.split("=", 1)[1]).resolve()
            i += 1
            continue
        cleaned.append(arg)
        i += 1
    if not cleaned:
        cleaned = list(DEFAULT_PIPELINE_ARGS)
    return config_path, cleaned


def sdk_python(cfg):
    """Use an optional mamay.python setting or the SDK Python from sdk_dir."""
    mamay = cfg.get("mamay", {})
    configured = mamay.get("python") or cfg.get("python")
    if configured:
        return str(configured)
    candidate = Path(cfg["sdk_dir"]) / "lib" / "py3-windows-x86_64" / "python.exe"
    return str(candidate) if candidate.exists() else sys.executable


def make_temp_config(cfg, model_id):
    """Create a root-level temp config; caller is responsible for unlinking it."""
    temp_cfg = absolutize_config(cfg, ROOT)
    original_llm = cfg.get("llm", {})
    mamay = temp_cfg.get("mamay", {})
    json_schema = mamay.get("json_schema", False)
    if not isinstance(json_schema, bool):
        raise ValueError("mamay.json_schema must be true or false")
    temp_llm = {
        "base_url": mamay["base_url"],
        "model": model_id,
        "temperature": original_llm.get("temperature", 0.3),
        "json_schema": json_schema,
        "extra_body": {},
        "timeout": int(mamay.get("request_timeout", 1800)),
    }
    if "api_key" in original_llm:
        temp_llm["api_key"] = original_llm["api_key"]
    temp_cfg["llm"] = temp_llm
    fd, name = tempfile.mkstemp(prefix=".mamay-config-", suffix=".json", dir=str(ROOT))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(temp_cfg, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except BaseException:
        try:
            Path(name).unlink()
        except OSError:
            pass
        raise
    return Path(name)


def pipeline_command(python, args, temp_config):
    return [str(python), str(ROOT / "pipeline.py")] + list(args) + ["--config", str(temp_config)]


def run_pipeline(command, timeout, stop_timeout=60):
    """Run one pipeline and kill its complete process tree on its own timeout."""
    timeout = float(timeout)
    if timeout <= 0:
        raise ValueError("pipeline timeout must be greater than zero")
    log("pipeline overall timeout: %g s" % timeout)
    with open_child_log() as stream:
        process = subprocess.Popen(
            command, cwd=str(ROOT), stdin=subprocess.DEVNULL,
            stdout=stream, stderr=stream, close_fds=True,
        )
    try:
        return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        log("pipeline exceeded %g s; stopping process tree PID %s" % (timeout, process.pid))
        try:
            # On Windows this is taskkill /T /F, so child pipeline processes do not
            # survive the wrapper's external timeout either.
            stop_process_tree(process.pid)
        except Exception:
            log("pipeline process-tree cleanup failed:\n%s" % traceback.format_exc().rstrip())
            try:
                process.kill()
            except Exception:
                log("pipeline root kill failed:\n%s" % traceback.format_exc().rstrip())
        try:
            process.wait(timeout=stop_timeout)
        except subprocess.TimeoutExpired:
            log("pipeline root PID %s did not exit; killing it" % process.pid)
            try:
                process.kill()
            except Exception:
                log("pipeline root kill failed:\n%s" % traceback.format_exc().rstrip())
            try:
                process.wait(timeout=5)
            except Exception:
                log("pipeline final wait failed:\n%s" % traceback.format_exc().rstrip())
        except Exception:
            log("pipeline cleanup wait failed:\n%s" % traceback.format_exc().rstrip())
            try:
                process.kill()
            except Exception:
                log("pipeline root kill failed:\n%s" % traceback.format_exc().rstrip())
            try:
                process.wait(timeout=5)
            except Exception:
                log("pipeline final wait failed:\n%s" % traceback.format_exc().rstrip())
        raise PipelineTimeoutError(
            "pipeline exceeded overall timeout of %g s; process tree cleanup attempted" % timeout
        ) from exc
    except BaseException:
        log("pipeline interrupted; stopping process tree PID %s" % process.pid)
        try:
            stop_process_tree(process.pid)
        except BaseException:
            log("pipeline process-tree cleanup failed:\n%s" % traceback.format_exc().rstrip())
            try:
                process.kill()
            except BaseException:
                log("pipeline root kill failed:\n%s" % traceback.format_exc().rstrip())
        try:
            process.wait(timeout=stop_timeout)
        except BaseException:
            log("pipeline cleanup wait failed:\n%s" % traceback.format_exc().rstrip())
            try:
                process.kill()
            except BaseException:
                log("pipeline root kill failed:\n%s" % traceback.format_exc().rstrip())
            try:
                process.wait(timeout=5)
            except BaseException:
                log("pipeline final wait failed:\n%s" % traceback.format_exc().rstrip())
        raise


def http_request(url, timeout, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    # Local servers must not be reached through a configured HTTP proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.getcode(), response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise RuntimeError("%s: HTTP %s %s" % (url, exc.code, detail))


def request_json(url, timeout, payload=None):
    _status, raw = http_request(url, timeout, payload)
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise RuntimeError("%s returned invalid JSON: %s" % (url, exc))


def health_url(base_url):
    parts = urlsplit(base_url)
    path = parts.path.rstrip("/")
    if path.endswith("/v1"):
        path = path[:-3]
    return urlunsplit((parts.scheme, parts.netloc, (path + "/health") if path else "/health", "", ""))


def model_ids(payload):
    data = payload.get("data", []) if isinstance(payload, dict) else []
    if not isinstance(data, list):
        return []
    return [str(item["id"]) for item in data if isinstance(item, dict) and item.get("id")]


def wait_for_server(base_url, timeout, process=None):
    """Wait for both /health and a non-empty /v1/models response."""
    deadline = time.monotonic() + float(timeout)
    last_error = "no response"
    while time.monotonic() <= deadline:
        if process is not None and process.poll() is not None:
            raise RuntimeError("server process exited with code %s" % process.returncode)
        try:
            remaining = max(1, min(5, int(deadline - time.monotonic()) + 1))
            http_request(health_url(base_url), remaining)
            payload = request_json(base_url.rstrip("/") + "/models", remaining)
            ids = model_ids(payload)
            if ids:
                log("models at %s: %s" % (base_url, ", ".join(ids)))
                return payload
            last_error = "empty /v1/models"
        except Exception as exc:
            last_error = str(exc)
        time.sleep(1)
    raise RuntimeError("server did not become ready at %s: %s" % (base_url, last_error))


def choose_model_id(payload, alias):
    ids = model_ids(payload)
    if not ids:
        raise RuntimeError("Mamay /v1/models returned no model IDs")
    alias = str(alias).lower()
    for model_id in ids:
        lowered = model_id.lower()
        if lowered == alias or alias in lowered or "mamay" in lowered:
            return model_id
    if len(ids) == 1:
        return ids[0]
    raise RuntimeError("cannot identify Mamay among reported models: %s" % ids)


def smoke_chat(base_url, model_id, timeout):
    payload = {
        "model": model_id,
        "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
        "max_tokens": 8,
        "temperature": 0,
    }
    response = request_json(base_url.rstrip("/") + "/chat/completions", timeout, payload)
    try:
        content = response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("invalid smoke chat response: %s" % exc)
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("smoke chat returned empty content")
    log("Mamay smoke chat: %s" % content.strip()[:200])
    return content.strip()


def mamay_command(mamay):
    return [
        str(mamay["llama_server"]), "-m", str(mamay["gguf"]),
        "-c", str(mamay["context"]), "-ngl", str(mamay["gpu_layers"]),
        "--host", str(mamay["host"]), "--port", str(mamay["port"]),
        "--alias", str(mamay["alias"]), "--parallel", str(mamay["parallel"]),
    ]


def start_mamay(mamay):
    log("starting Mamay: %s" % subprocess.list2cmdline(mamay_command(mamay)))
    log_file = ROOT / "logs" / "mamay_server.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    # The server writes to this file through its inherited stdout handle.  Keep
    # a byte offset so diagnostics from this launch never mix with old runs.
    offset = log_file.stat().st_size if log_file.exists() else 0
    with log_file.open("ab") as stream:
        process = subprocess.Popen(
            mamay_command(mamay), cwd=str(ROOT), stdin=subprocess.DEVNULL,
            stdout=stream, stderr=stream, close_fds=True,
        )
    return process, offset


def read_server_log(offset):
    """Return only the bytes appended to the Mamay server log from offset."""
    log_file = ROOT / "logs" / "mamay_server.log"
    try:
        with log_file.open("rb") as stream:
            stream.seek(max(0, int(offset or 0)))
            return stream.read().decode("utf-8", "replace")
    except FileNotFoundError:
        return ""


def mamay_fit_problem(text):
    """Return the evidence line when llama.cpp could not fit the model in VRAM."""
    for line in str(text or "").splitlines():
        lowered = line.lower()
        if "failed to fit params" in lowered or (
                "n_gpu_layers already set by user" in lowered and "abort" in lowered):
            return line.strip()
    return None


def last_eval_tokens_per_second(text):
    """Extract the last llama.cpp eval or generation tokens-per-second value."""
    text = str(text or "")
    number = r"([0-9]+(?:\.[0-9]+)?)"
    eval_pattern = re.compile(
        r"eval\s+time\s*=.*?\([^)]*?" + number + r"\s+tokens?\s+per\s+second\s*\)",
        re.IGNORECASE,
    )
    tg_pattern = re.compile(
        r"(?<![\w])tg\s*=\s*" + number + r"\s*t/s(?![\w])",
        re.IGNORECASE,
    )
    matches = []
    for pattern in (eval_pattern, tg_pattern):
        matches.extend((match.start(), float(match.group(1))) for match in pattern.finditer(text))
    if not matches:
        return None
    return max(matches, key=lambda item: item[0])[1]


def listening_pids(port):
    port = int(port)
    netstat_detail = ""
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, close_fds=True,
            universal_newlines=True, encoding="utf-8", errors="replace", timeout=30,
        )
        output = result.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", "replace")
        if result.returncode == 0 and output.strip():
            pids = set()
            for line in output.splitlines():
                fields = line.split()
                if len(fields) < 5 or fields[0].upper() != "TCP" or not fields[2].endswith(":0"):
                    continue
                if fields[1].rsplit(":", 1)[-1] == str(port):
                    try:
                        pids.add(int(fields[4]))
                    except ValueError:
                        continue
            return pids
        netstat_detail = "exit code %s: %s" % (result.returncode, output.strip())
    except (OSError, subprocess.SubprocessError) as exc:
        netstat_detail = str(exc)

    command = (
        "Get-NetTCPConnection -State Listen -LocalPort %d | "
        "Select-Object OwningProcess | ConvertTo-Json -Compress" % port
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            close_fds=True, universal_newlines=True, encoding="utf-8", errors="replace", timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("netstat failed: %s; PowerShell fallback failed: %s"
                           % (netstat_detail, exc)) from exc
    output = result.stdout or ""
    if isinstance(output, bytes):
        output = output.decode("utf-8", "replace")
    if result.returncode:
        raise RuntimeError("netstat failed: %s; PowerShell fallback failed: %s"
                           % (netstat_detail, output.strip()))
    text = output.strip()
    if not text:
        return set()
    try:
        payload = json.loads(text)
    except ValueError as exc:
        raise RuntimeError("cannot parse PowerShell listener output: %s" % text[:500]) from exc
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        raise RuntimeError("invalid PowerShell listener output: %s" % text[:500])
    pids = set()
    for item in payload:
        value = item.get("OwningProcess") if isinstance(item, dict) else item
        try:
            pids.add(int(value))
        except (TypeError, ValueError) as exc:
            raise RuntimeError("invalid listener PID in PowerShell output: %r" % value) from exc
    return pids


def read_processes():
    command = ("Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,"
               "Name,CommandLine | ConvertTo-Json -Compress")
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        close_fds=True, universal_newlines=True, encoding="utf-8", errors="replace", timeout=30,
    )
    if result.returncode:
        detail = result.stdout or getattr(result, "stderr", "") or ""
        raise RuntimeError("cannot inspect Windows processes: %s" % detail.strip())
    text = result.stdout.strip()
    try:
        payload = json.loads(text)
    except ValueError:
        start, end = text.find("["), text.rfind("]")
        if start < 0 or end < start:
            raise RuntimeError("cannot parse Windows process list")
        payload = json.loads(text[start:end + 1])
    if isinstance(payload, dict):
        payload = [payload]
    return payload or []


def process_alive(pid):
    """Return whether a PID still exists and has not exited."""
    pid = int(pid)
    if os.name != "nt" or not hasattr(ctypes, "WinDLL"):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError as exc:
            if exc.errno == 3:  # ESRCH
                return False
            raise
        return True

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel32.OpenProcess
    open_process.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
    open_process.restype = ctypes.c_void_p
    # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION is sufficient to wait
    # for process exit without requiring a full process query handle.
    handle = open_process(0x00100000 | 0x00001000, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER: the PID is gone.
            return False
        # Inspection can be denied for a live protected process.  Let
        # taskkill/ctypes decide instead of skipping the cleanup.
        return True
    try:
        wait = kernel32.WaitForSingleObject
        wait.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        wait.restype = ctypes.c_uint
        result = wait(handle, 0)
        if result == 0:  # WAIT_OBJECT_0
            return False
        # WAIT_TIMEOUT, WAIT_FAILED and unknown results conservatively mean
        # that the process may still be alive and should be terminated.
        return True
    finally:
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_int
        close_handle(handle)


def _terminate_windows_process(pid):
    """Terminate one Windows process without relying on taskkill's exit code."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel32.OpenProcess
    open_process.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
    open_process.restype = ctypes.c_void_p
    handle = open_process(0x0001, False, int(pid))  # PROCESS_TERMINATE
    if not handle:
        error = ctypes.get_last_error()
        raise OSError(error, "OpenProcess(PROCESS_TERMINATE) failed for PID %s" % pid)
    try:
        terminate = kernel32.TerminateProcess
        terminate.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        terminate.restype = ctypes.c_int
        if not terminate(handle, 1):
            error = ctypes.get_last_error()
            raise OSError(error, "TerminateProcess failed for PID %s" % pid)
    finally:
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = [ctypes.c_void_p]
        close_handle.restype = ctypes.c_int
        close_handle(handle)


def stop_process_tree(pid):
    """Kill only a PID already identified by the caller, including its children."""
    pid = int(pid)
    if os.name != "nt":
        try:
            # Windows Python has no SIGKILL constant; 9 is its POSIX value.
            os.kill(pid, getattr(signal, "SIGKILL", 9))
        except ProcessLookupError:
            pass
        except OSError as exc:
            raise RuntimeError("os.kill PID %s failed: %s" % (pid, exc)) from exc
        return

    try:
        if not process_alive(pid):
            log("PID %s already exited" % pid)
            return
    except Exception as exc:
        # A failed liveness probe must not prevent taskkill from doing its job.
        log("process_alive PID %s failed; trying taskkill: %s" % (pid, exc))

    task_error = ""
    try:
        # A temporary file keeps taskkill output away from wrapper std handles.
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as stream:
            result = subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                stdout=stream, stderr=stream, close_fds=True, timeout=30,
            )
            stream.seek(0)
            output = stream.read().strip()
        for captured in (getattr(result, "stdout", None), getattr(result, "stderr", None)):
            if not output and captured:
                output = captured.decode("utf-8", "replace").strip() if isinstance(captured, bytes) else str(captured).strip()
        if result.returncode == 0:
            log("taskkill PID %s: %s" % (pid, output))
            return
        task_error = "exit code %s: %s" % (result.returncode, output)
        lowered = output.casefold()
        if any(marker in lowered for marker in ("no running instance", "not found", "не знайдено")):
            log("taskkill PID %s: %s" % (pid, output))
            return
        if not process_alive(pid):
            log("PID %s already exited after taskkill: %s" % (pid, output))
            return
    except Exception as exc:
        task_error = "%s: %s" % (type(exc).__name__, exc)

    try:
        _terminate_windows_process(pid)
    except Exception as exc:
        try:
            alive = process_alive(pid)
        except Exception as alive_exc:
            raise RuntimeError("taskkill PID %s failed: %s; ctypes fallback failed: %s; "
                               "process_alive failed: %s"
                               % (pid, task_error, exc, alive_exc)) from exc
        if not alive:
            log("PID %s already exited; ctypes fallback failed: %s" % (pid, exc))
            return
        raise RuntimeError("taskkill PID %s failed: %s; ctypes fallback failed: %s"
                           % (pid, task_error, exc)) from exc
    log("taskkill PID %s failed; ctypes fallback terminated PID %s: %s"
        % (pid, pid, task_error))


def port_open(host, port):
    connect_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    try:
        with socket.create_connection((connect_host, int(port)), timeout=1):
            return True
    except OSError:
        return False


def wait_for_port_free(host, port, timeout):
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() <= deadline:
        if not port_open(host, port):
            return
        time.sleep(0.5)
    raise RuntimeError("port %s is still occupied" % port)


def ensure_port_available(host, port):
    if port_open(host, port):
        raise RuntimeError("Mamay port %s is already occupied" % port)


def vram_pids():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            close_fds=True, universal_newlines=True, encoding="utf-8", errors="replace", timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode:
        return None
    pids = set()
    for line in result.stdout.splitlines():
        first = line.split(",", 1)[0].strip()
        if first.isdigit():
            pids.add(int(first))
    return pids


def gpu_memory_total_bytes():
    """Return aggregate GPU memory capacity from nvidia-smi, or fail explicitly."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            close_fds=True, universal_newlines=True, encoding="utf-8", errors="replace", timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("cannot query GPU memory with nvidia-smi: %s" % exc) from exc
    if result.returncode:
        raise RuntimeError("nvidia-smi failed while querying GPU memory: %s" % result.stdout.strip())
    values = []
    for line in result.stdout.splitlines():
        value = line.strip()
        if not value.isdigit():
            raise RuntimeError("invalid nvidia-smi GPU memory value: %r" % value)
        values.append(int(value))
    if not values:
        raise RuntimeError("nvidia-smi reported no GPUs")
    return sum(values) * 1024 * 1024


def check_mamay_vram(mamay):
    """Reject full-offload GGUFs larger than the aggregate installed VRAM."""
    try:
        gpu_layers = int(mamay.get("gpu_layers", 0))
    except (TypeError, ValueError) as exc:
        raise RuntimeError("mamay.gpu_layers must be an integer") from exc
    if gpu_layers < 999:
        return
    gguf = Path(mamay["gguf"])
    try:
        model_bytes = gguf.stat().st_size
    except OSError as exc:
        raise RuntimeError("cannot read Mamay GGUF size at %s: %s" % (gguf, exc)) from exc
    memory_bytes = gpu_memory_total_bytes()
    if model_bytes > memory_bytes:
        raise RuntimeError(
            "Mamay GGUF is larger than total GPU memory (%0.1f GiB > %0.1f GiB); "
            "original server was not stopped. Reduce gpu_layers or use a smaller quantization."
            % (model_bytes / (1024 ** 3), memory_bytes / (1024 ** 3))
        )
    log("GPU memory preflight passed: GGUF %0.1f GiB, total VRAM %0.1f GiB"
        % (model_bytes / (1024 ** 3), memory_bytes / (1024 ** 3)))


def wait_for_vram_release(pids, timeout):
    """Wait for the killed processes to leave nvidia-smi, when available."""
    if not pids:
        return
    deadline = time.monotonic() + float(timeout)
    current = set()
    while time.monotonic() <= deadline:
        current = vram_pids()
        if current is None:
            log("nvidia-smi unavailable; VRAM wait skipped")
            return
        if not current.intersection(pids):
            return
        time.sleep(1)
    raise RuntimeError("killed processes still hold VRAM: %s" % sorted(current.intersection(pids)))


def is_original_process(process, original):
    name = str(process.get("Name", "")).lower()
    if name not in ("python.exe", "basalt.exe", "llama-server.exe"):
        return False
    command = str(process.get("CommandLine") or "")
    lowered = command.lower()
    if not command:
        return False
    port = str(original["port"])
    has_port = "--port" in lowered and re.search(r"(?<!\d)%s(?!\d)" % re.escape(port), command) is not None
    model_name = _basename(original.get("model", ""))
    is_server = "serve.server" in lowered and has_port
    is_engine = (name == "basalt.exe" or "basalt.exe" in lowered) and model_name and model_name in lowered
    return bool(is_server or is_engine)


def _tree_pids(roots, by_pid):
    """Include every descendant, not only processes with a matching command line."""
    result = set(roots)
    changed = True
    while changed:
        changed = False
        for pid, item in by_pid.items():
            parent = item.get("ParentProcessId")
            if parent is not None and int(parent) in result and pid not in result:
                result.add(pid)
                changed = True
    return result


def _root_ancestor(listener, by_pid, original):
    """Walk up from the port owner and select the highest matching server ancestor."""
    current = listener
    root = None
    seen = set()
    while current in by_pid and current not in seen:
        seen.add(current)
        if is_original_process(by_pid[current], original):
            root = current
        parent = by_pid[current].get("ParentProcessId")
        if parent is None:
            break
        current = int(parent)
    if root is None:
        raise RuntimeError("no matching server ancestor for listener PID %s" % listener)
    return root


def stop_original_server(original, state=None):
    """Stop the root tree of the configured server, never unrelated Python PIDs."""
    if state is None:
        state = {"killed": False}
    port = int(original["port"])
    listeners = listening_pids(port)
    if not listeners:
        log("original server port %s is not listening" % port)
        return []
    processes = read_processes()
    by_pid = {int(item["ProcessId"]): item for item in processes if item.get("ProcessId") is not None}
    matching = {pid for pid, item in by_pid.items() if is_original_process(item, original)}
    roots = set()
    for pid in listeners:
        if pid not in by_pid:
            raise RuntimeError("listener PID %s was not identified; refusing to kill it" % pid)
        if pid not in matching:
            raise RuntimeError("listener PID %s does not match the configured server" % pid)
        roots.add(_root_ancestor(pid, by_pid, original))
    if not roots:
        raise RuntimeError("no identified original server process tree")
    tree = _tree_pids(roots, by_pid)
    for root in sorted(roots):
        state["killed"] = True
        stop_process_tree(root)
    pending = set(tree)
    while pending:
        current = {int(item["ProcessId"]): item for item in read_processes()
                   if item.get("ProcessId") is not None}
        survivors = []
        for pid in sorted(pending):
            live = current.get(pid)
            if live is None:
                pending.remove(pid)
                continue
            try:
                alive = process_alive(pid)
            except Exception as exc:
                log("process_alive original-tree PID %s failed: %s" % (pid, exc))
                alive = True
            if not alive:
                log("original-tree PID %s already exited" % pid)
                pending.remove(pid)
                continue
            previous = by_pid[pid]
            if (str(live.get("Name", "")).casefold() != str(previous.get("Name", "")).casefold()
                    or str(live.get("CommandLine") or "") != str(previous.get("CommandLine") or "")):
                log("not stopping PID %s after process identity changed" % pid)
                pending.remove(pid)
                continue
            survivors.append(pid)
        if not survivors:
            break
        pid = survivors[0]
        log("stopping surviving original-tree PID %s" % pid)
        try:
            stop_process_tree(pid)
        except Exception as exc:
            try:
                alive = process_alive(pid)
            except Exception:
                alive = True
            if alive:
                raise
            log("original-tree PID %s exited during stop: %s" % (pid, exc))
        pending.remove(pid)
    wait_for_port_free(original["host"], port, original.get("stop_timeout", 60))
    # Include descendants such as basalt --serve even when their command line
    # does not contain --port; this is the GPU ownership check after taskkill.
    wait_for_vram_release(tree, original.get("vram_timeout", 120))
    log("stopped original root tree(s) %s; tree PIDs: %s" % (sorted(roots), sorted(tree)))
    return sorted(tree)


def is_mamay_process(process, mamay):
    name = str(process.get("Name", "")).lower()
    command = str(process.get("CommandLine") or "").lower()
    if name != "llama-server.exe" or not command:
        return False
    return _basename(mamay.get("gguf", "")) in command or str(mamay.get("alias", "")).lower() in command


def stop_mamay(process, mamay):
    """Stop the started tree and any identified listener left as its child."""
    port = int(mamay["port"])
    candidates = []
    if process is not None:
        candidates.append(int(process.pid))
    listeners = set()
    processes = {}
    errors = []
    try:
        listeners = listening_pids(port)
        processes = {int(item["ProcessId"]): item for item in read_processes()
                     if item.get("ProcessId") is not None}
    except Exception as exc:
        errors.append("Mamay cleanup inspection: %s" % exc)
        log("Mamay cleanup inspection failed: %s\n%s" % (exc, traceback.format_exc().rstrip()))
    for pid in listeners:
        item = processes.get(pid)
        if item is not None and is_mamay_process(item, mamay):
            candidates.append(pid)
        elif item is not None:
            log("refusing to kill unrelated Mamay-port listener PID %s" % pid)
    for pid in dict.fromkeys(candidates):
        try:
            stop_process_tree(pid)
        except Exception as exc:
            errors.append(str(exc))
            log("Mamay stop error: %s\n%s" % (exc, traceback.format_exc().rstrip()))
    try:
        wait_for_port_free(mamay["host"], port, mamay.get("stop_timeout", 60))
    except Exception as exc:
        errors.append(str(exc))
        log("Mamay port cleanup failed: %s\n%s" % (exc, traceback.format_exc().rstrip()))
    if errors:
        raise RuntimeError("; ".join(errors))
    log("Mamay stopped")


def _normalized_model(value):
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def restored_model_matches(ids, expected_values):
    for reported in ids:
        reported_normalized = _normalized_model(reported)
        for expected in expected_values:
            expected_normalized = _normalized_model(expected)
            if not expected_normalized or not reported_normalized:
                continue
            if expected_normalized in reported_normalized or (
                    len(reported_normalized) >= 12 and reported_normalized in expected_normalized):
                return True
    return False


def restored_model_ready(payload, expected_values):
    """Return whether the expected model is present and no longer loading."""
    data = payload.get("data", []) if isinstance(payload, dict) else []
    if not isinstance(data, list):
        return False
    for item in data:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        if not restored_model_matches([str(item["id"])], expected_values):
            continue
        status = item.get("status")
        if isinstance(status, dict):
            value = status.get("value")
        elif isinstance(status, str):
            value = status
        else:
            value = None
        if value is not None and str(value).strip().lower() in ("loading", "starting"):
            return False
        return True
    return False


def wait_for_restored_model(base_url, timeout, expected_values, initial_payload=None):
    """Poll /v1/models until the restored model leaves loading/starting."""
    deadline = time.monotonic() + float(timeout)
    payload = initial_payload
    last_error = "no ready original model"
    while True:
        if payload is not None and restored_model_ready(payload, expected_values):
            return payload
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("restored server is still loading: %s" % last_error)
        time.sleep(min(1, remaining))
        try:
            payload = request_json(
                base_url.rstrip("/") + "/models", max(1, min(5, int(remaining) + 1))
            )
            last_error = "no ready original model"
        except Exception as exc:
            last_error = str(exc)


def start_restore_launcher(launcher):
    """Launch the restore batch without waiting for its console or `pause`.

    On Windows the outer cmd has only DEVNULL handles, while `start` creates a
    separate, visible console for the inner cmd.  The inner `< nul` gives the
    batch's `pause` an immediate EOF; basalt keeps the new console's live
    stdout/stderr instead of inheriting the wrapper's pipes.
    """
    if os.name == "nt":
        # Do not use /MIN or CREATE_NO_WINDOW: the restored server must be visible.
        # Quote both the executable and inner command to preserve paths with spaces.
        inner = 'cmd.exe /c ""%s" < nul"' % str(launcher)
        command = 'cmd.exe /c start "" %s' % inner
        return subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True,
        )
    return subprocess.Popen(
        [str(launcher)], cwd=str(launcher.parent), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        close_fds=True,
    )


def restore_original(cfg, mamay):
    original = mamay["original"]
    launcher = Path(mamay["restore_launcher"])
    if not launcher.exists():
        raise RuntimeError("restore launcher does not exist: %s" % launcher)
    parts = urlsplit(original["base_url"])
    host = original.get("host") or parts.hostname or "127.0.0.1"
    port = int(original.get("port") or parts.port or 80)
    # A launcher must not start while the old server still owns its port.
    wait_for_port_free(host, port, original.get("restore_port_timeout", 10))
    log("restoring original model through %s" % launcher)
    start_restore_launcher(launcher)
    timeout = original.get("startup_timeout", 300)
    payload = wait_for_server(original["base_url"], timeout)
    ids = model_ids(payload)
    expected = [cfg.get("llm", {}).get("model", ""), original.get("model", "")]
    if not restored_model_matches(ids, expected):
        raise RuntimeError("restored server does not report the original model: %s" % ids)
    payload = wait_for_restored_model(original["base_url"], timeout, expected, payload)
    log("original model restored and verified: %s" % model_ids(payload))


def run_handoff(config_path, pipeline_args):
    cfg = read_config(config_path)
    mamay = cfg.get("mamay")
    if not isinstance(mamay, dict):
        raise RuntimeError("config.json has no mamay section")
    temp_path = None
    mamay_process = None
    original_state = {"killed": False}
    exit_code = 0
    errors = []
    try:
        check_mamay_vram(mamay)
        stopped = stop_original_server(mamay["original"], original_state)
        log("original server stop result: %s" % stopped)
        ensure_port_available(mamay["host"], mamay["port"])
        mamay_process, server_log_offset = start_mamay(mamay)
        payload = wait_for_server(mamay["base_url"], mamay.get("startup_timeout", 300), mamay_process)
        fit_chunk = read_server_log(server_log_offset)
        fit_problem = mamay_fit_problem(fit_chunk)
        if fit_problem:
            raise RuntimeError(
                "Mamay could not fit the model in VRAM: \"%s\". "
                "Check mamay.gpu_layers, mamay.context, or use a smaller GGUF quantization."
                % fit_problem
            )
        model_id = choose_model_id(payload, mamay["alias"])
        smoke_chat(mamay["base_url"], model_id, mamay.get("smoke_timeout", 120))
        speed_chunk = read_server_log(server_log_offset)
        tps = last_eval_tokens_per_second(speed_chunk)
        min_tps = float(mamay.get("min_tokens_per_second", 5.0))
        if tps is not None and tps < min_tps:
            raise RuntimeError(
                "Mamay speed guardrail failed: tps=%s, min_tokens_per_second=%s; "
                "model is likely running on CPU" % (tps, min_tps)
            )
        if tps is None:
            log("WARNING: Mamay tokens per second not found; speed guardrail skipped")
        temp_path = make_temp_config(cfg, model_id)
        command = pipeline_command(sdk_python(cfg), pipeline_args, temp_path)
        log("pipeline command: %s" % subprocess.list2cmdline(command))
        returncode = run_pipeline(
            command, mamay.get("pipeline_timeout", DEFAULT_PIPELINE_TIMEOUT),
            mamay.get("stop_timeout", 60),
        )
        if returncode:
            exit_code = returncode or 1
            errors.append("pipeline exited with code %s" % returncode)
    except PipelineTimeoutError as exc:
        exit_code = 124
        errors.append(str(exc))
        log("ERROR: %s" % exc)
    except KeyboardInterrupt:
        exit_code = 130
        errors.append("KeyboardInterrupt")
        log("KeyboardInterrupt; starting cleanup and restore")
    except Exception as exc:
        if not exit_code:
            exit_code = 1
        errors.append(str(exc))
        log("ERROR: %s\n%s" % (exc, traceback.format_exc().rstrip()))
    finally:
        signal_handler_saved = False
        previous_sigint = None
        try:
            previous_sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
            signal_handler_saved = True
        except ValueError as exc:
            log("cannot ignore SIGINT during cleanup: %s" % exc)
        try:
            if mamay_process is not None:
                try:
                    stop_mamay(mamay_process, mamay)
                except KeyboardInterrupt as exc:
                    if not exit_code:
                        exit_code = 130
                    errors.append("KeyboardInterrupt during Mamay cleanup: %s" % exc)
                    log("KeyboardInterrupt during Mamay cleanup:\n%s" % traceback.format_exc().rstrip())
                except Exception as exc:
                    if not exit_code:
                        exit_code = 1
                    errors.append("Mamay cleanup: %s" % exc)
                    log("Mamay cleanup failed:\n%s" % traceback.format_exc().rstrip())
            if temp_path is not None:
                try:
                    Path(temp_path).unlink()
                except FileNotFoundError:
                    pass
                except KeyboardInterrupt as exc:
                    if not exit_code:
                        exit_code = 130
                    errors.append("KeyboardInterrupt during temp config cleanup: %s" % exc)
                    log("KeyboardInterrupt during temp config cleanup:\n%s"
                        % traceback.format_exc().rstrip())
                except Exception as exc:
                    if not exit_code:
                        exit_code = 1
                    errors.append("temp config cleanup: %s" % exc)
                    log("temp config cleanup failed:\n%s" % traceback.format_exc().rstrip())
            if original_state["killed"]:
                try:
                    restore_original(cfg, mamay)
                except KeyboardInterrupt as exc:
                    if not exit_code:
                        exit_code = 130
                    errors.append("KeyboardInterrupt during restore: %s" % exc)
                    log("KeyboardInterrupt during restore:\n%s" % traceback.format_exc().rstrip())
                except Exception as exc:
                    if not exit_code:
                        exit_code = 1
                    errors.append("restore: %s" % exc)
                    log("restore failed:\n%s" % traceback.format_exc().rstrip())
        finally:
            if signal_handler_saved:
                signal.signal(signal.SIGINT, previous_sigint)
    if errors:
        log("FAIL: %s" % " | ".join(errors))
        return exit_code or 1
    log("OK: Mamay handoff and original-model restore completed")
    return 0


def _flush_standard_streams():
    """Flush stdio without letting a broken handle become interpreter exit 120."""
    for name in ("stdout", "stderr"):
        try:
            getattr(sys, name).flush()
            continue
        except Exception:
            pass
        try:
            # CPython flushes sys.stdout/sys.stderr again during finalization.
            # Replace a broken stream so that second flush also succeeds.
            replacement = open(os.devnull, "w", encoding="utf-8")
            setattr(sys, name, replacement)
        except Exception:
            pass


def main(argv=None):
    try:
        config_path, pipeline_args = parse_cli(argv)
        return run_handoff(config_path, pipeline_args)
    except KeyboardInterrupt:
        log("KeyboardInterrupt before handoff")
        return 130
    except Exception as exc:
        log("FAIL: %s" % exc)
        return 1
    finally:
        _flush_standard_streams()


if __name__ == "__main__":
    sys.exit(main())