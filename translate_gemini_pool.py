"""Run the Ren'Py translation pipeline with a pool of Gemini models.

Python 3.9+ standard library only.  The wrapper deliberately leaves the
original config untouched and gives every model its own temporary config.
``--limit`` is passed to each pipeline invocation; the pool stops at the first
successful (exit 0) invocation.
"""
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config.json"
DAILY_QUOTA = "денна квота API вичерпана"
LLM_OVERLAY_KEYS = (
    "min_interval_seconds", "rate_limit_wait", "rate_limit_retries",
    "temperature", "extra_body", "timeout",
)


def emit(message):
    """Print a short status line without letting a broken console abort cleanup."""
    try:
        print(message, flush=True)
    except Exception:
        pass


def parse_cli(argv=None):
    """Return (pool config path, arguments after the translate command)."""
    args = list(sys.argv[1:] if argv is None else argv)
    config_path = DEFAULT_CONFIG
    cleaned = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--config":
            if i + 1 >= len(args):
                raise ValueError("--config потребує значення")
            config_path = Path(args[i + 1]).resolve()
            i += 2
            continue
        if arg.startswith("--config="):
            value = arg.split("=", 1)[1]
            if not value:
                raise ValueError("--config потребує значення")
            config_path = Path(value).resolve()
            i += 1
            continue
        cleaned.append(arg)
        i += 1
    if not cleaned or cleaned[0] != "translate":
        raise ValueError("очікується команда translate")
    return config_path, cleaned[1:]


def read_config(path):
    path = Path(path).resolve()
    try:
        cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError("не вдалося прочитати конфіг %s: %s" % (path, exc)) from exc
    if not isinstance(cfg, dict):
        raise ValueError("конфіг має бути JSON-об'єктом: %s" % path)
    return path, cfg


def pool_settings(cfg):
    pool = cfg.get("gemini_pool")
    if not isinstance(pool, dict):
        raise ValueError("у конфізі відсутня секція gemini_pool")
    models = pool.get("models")
    if (not isinstance(models, list) or not models or
            not all(isinstance(model, str) and model.strip() for model in models)):
        raise ValueError("gemini_pool.models має бути непорожнім списком моделей")
    if not isinstance(cfg.get("llm"), dict) or not cfg["llm"].get("base_url"):
        raise ValueError("базовий конфіг повинен мати llm.base_url")
    return pool, [model.strip() for model in models]


def make_temp_config(base_cfg, config_dir, model, index, pool):
    """Create one temporary config; the caller removes it in finally."""
    temp_cfg = copy.deepcopy(base_cfg)
    llm = temp_cfg.setdefault("llm", {})
    # A top-level key is supported for configs that do not keep the key in llm.
    if not llm.get("api_key") and base_cfg.get("api_key") is not None:
        llm["api_key"] = base_cfg["api_key"]
    if "batch_size" in pool:
        # Keep the documented llm overlay and the pipeline's top-level setting.
        llm["batch_size"] = pool["batch_size"]
        temp_cfg["batch_size"] = pool["batch_size"]
    for key in LLM_OVERLAY_KEYS:
        if key in pool:
            llm[key] = copy.deepcopy(pool[key])
    llm["model"] = model
    path = Path(config_dir) / (".mamay-config-pool-%d-%d.json" % (os.getpid(), index))
    path.write_text(json.dumps(temp_cfg, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return path


def as_text(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def combined_output(stdout, stderr):
    stdout, stderr = as_text(stdout), as_text(stderr)
    if stdout and stderr and not stdout.endswith("\n"):
        stdout += "\n"
    return stdout + stderr


def last_line(output):
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1][:240] if lines else "немає виводу"


def append_log(root, model, returncode, stdout, stderr):
    path = Path(root) / "logs" / "gemini_pool.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write("\n=== модель %s | exit %s ===\n" % (model, returncode))
        stream.write("stdout:\n")
        stream.write(as_text(stdout))
        if as_text(stdout) and not as_text(stdout).endswith("\n"):
            stream.write("\n")
        stream.write("stderr:\n")
        stream.write(as_text(stderr))
        if as_text(stderr) and not as_text(stderr).endswith("\n"):
            stream.write("\n")


def run_pool(config_path, pipeline_args, root=None):
    """Try models in order and return 0 on success or 2 after exhaustion."""
    config_path, base_cfg = read_config(config_path)
    root = Path(root).resolve() if root is not None else ROOT
    pool, models = pool_settings(base_cfg)
    reasons = []
    for index, model in enumerate(models):
        temp_path = config_path.parent / (".mamay-config-pool-%d-%d.json" % (
            os.getpid(), index))
        try:
            temp_path = make_temp_config(base_cfg, config_path.parent, model, index, pool)
            command = [sys.executable, "pipeline.py", "translate", "--config",
                       str(temp_path)] + list(pipeline_args)
            try:
                completed = subprocess.run(
                    command, capture_output=True, text=True, encoding="utf-8",
                    errors="replace", cwd=str(root))
            except Exception as exc:
                returncode, stdout, stderr = 1, "", str(exc)
            else:
                returncode = completed.returncode
                stdout, stderr = completed.stdout, completed.stderr
            output = combined_output(stdout, stderr)
            try:
                append_log(root, model, returncode, stdout, stderr)
            except OSError as exc:
                emit("ПОПЕРЕДЖЕННЯ: не вдалося дописати лог: %s" % exc)
            emit("%s: exit %s, %s" % (model, returncode, last_line(output)))
            if returncode == 0:
                return 0
            if DAILY_QUOTA.lower() in output.lower():
                reason = DAILY_QUOTA
            else:
                reason = "exit %s: %s" % (returncode, last_line(output))
            reasons.append("%s: %s" % (model, reason))
        except Exception as exc:
            reasons.append("%s: %s" % (model, exc))
            emit("%s: помилка, %s" % (model, exc))
        finally:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                emit("ПОПЕРЕДЖЕННЯ: не вдалося видалити %s: %s" % (temp_path, exc))
    emit("Усі моделі вичерпано; успішного запуску немає:")
    for reason in reasons:
        emit("  " + reason)
    return 2


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        config_path, pipeline_args = parse_cli(argv)
        return run_pool(config_path, pipeline_args)
    except Exception as exc:
        emit("ПОМИЛКА: %s" % exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())