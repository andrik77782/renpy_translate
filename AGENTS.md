# AGENTS.md

## Backend для перекладу

- Для **live translation** цього проєкту використовується **Gemma 4 26B A4B Ultra Uncensored** (`gemma4-un`, порт `10109`, launcher `C:\basalt090\start_basalt_10109.bat`).
- Фіксовані параметри живого Gemma 4 (`10109`):
  - Launcher `C:\basalt090\start_basalt_10109.bat`: **26B A4B**, `--kv fp8`, `--max-context 65465`, `--vram-reserve-mib 512`, `--grammar`.
  - `llm` у `.mamay-config-gemma-live.json`: `model` = `gemma4-un`, `base_url` = `http://127.0.0.1:10109/v1`, `temperature` = `0.3`, `json_schema` = `true`, `extra_body` = `{"reasoning_budget_tokens": 1024}`.
- Без `reasoning_budget_tokens` модель витрачає ~47K reasoning-токенів на батч (~190 с); із бюджетом 1024 — ~0.6 с/рядок.
- **Nemo** (порт `10107`) і **Mamay** (порт `10108`, `translate_with_mamay.py`) для **live translation** цього проєкту не використовуються.
- Інший backend допускається лише після явного рішення користувача.
