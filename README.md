# Українізатор для Ren'Py (en -> uk)

## Підготовка (PowerShell, у теці проєкту)
1. `git clone https://github.com/CensoredUsername/unrpyc tools/unrpyc` (потрібно, лише якщо в грі .rpyc без .rpy).
2. Перед першим запуском скопіюйте приклад: `Copy-Item config.example.json config.json`. У `config.json` відредагуйте локальні шляхи, зокрема `game_dir` (корінь встановленої гри поза `workspace`), `base_url` і `model`. `test_game_dir` - окрема чиста копія гри для тесту (можна лишити порожнім).
3. Заповніть `glossary.json`.
4. `$py = "<REN'PY_SDK>\lib\py3-windows-x86_64\python.exe"` (замініть `<REN'PY_SDK>` на шлях до локального Ren'Py SDK).

## Робота
    & $py pipeline.py extract
    & $py pipeline.py templates
    & $py pipeline.py scan                      # обсяг і змінні [..]
    & $py pipeline.py translate --limit 20      # ПЕРШИЙ ПРОГІН (короткий, для оцінки якості перекладу перед повним запуском)
    & $py pipeline.py translate                 # решта; можна переривати
    & $py pipeline.py build --allow-partial     # перевірка + lint + zip

`all` = extract, templates, translate, build.
`--only "step1*"` перекладає вибрані файли.

## Mamay handoff
`translate_with_mamay.py` — wrapper для перекладу через окремий Mamay backend. Він зупиняє попередній Nemo-сервер, запускає Mamay, виконує health/models/smoke-перевірки й передає `pipeline.py` тимчасовий `--config`; у `finally` видаляє тимчасовий config, зупиняє Mamay і автоматично відновлює попередню модель.

Типова команда:
    & $py translate_with_mamay.py translate --only "Step 1/*" --limit 200

Backend налаштовується окремим розділом `mamay` у `config.json` (зокрема `gguf`, `llama_server`, `restore_launcher`, `base_url`, `port`, `context`, `gpu_layers`, `pipeline_timeout` і `min_tokens_per_second`); розділ `llm` не змінюється. Guardrails включають VRAM preflight, перевірки fit-попереджень і швидкості генерації, а також поріг `mamay.min_tokens_per_second`. Логи записуються в `logs/mamay_handoff.log` та `logs/mamay_server.log`.

## Що варто знати
- Ручні правки в .rpy не перезаписуються. `--force` дозволений лише з `--only` і замінює переклади лише у вибраних файлах.
- `replaceable` задає імена змінних у квадратних дужках, які модель може опустити та граматично перебудувати.
- `gender.enabled` вмикає або вимикає форми `{ukg=чол|жін|нейтр}`. Для гри без вибору гендера встановіть `false`; для гри з вибором задайте `pronoun_variable` (змінну в `store`) і відповідні `masculine_values`/`feminine_values`.
- Для Mamay `json_schema` вимкнено за замовчуванням; увімкніть `mamay.json_schema`, якщо локальний сервер підтримує JSON Schema.
- Зміни глосарія, prompt або моделі не перезаписують уже заповнені рядки. Для порожніх рядків кеш автоматично інвалідується; щоб примусово оновити готові переклади, використовуйте `--force`.
- Ren'Py SDK та `unrpyc` мають timeout `renpy_timeout` у секундах (за замовчуванням 1800); їхній stdin закритий.
- Перед handoff із `gpu_layers >= 999` перевіряється, чи вміщується GGUF у сумарну VRAM за `nvidia-smi`; якщо перевірка неможлива або пам'яті бракує, оригінальний сервер не зупиняється.
- Кеш: `cache/translations.jsonl`.
- `keep_fonts`: маски шрифтів, які не треба замінювати (іконки).
- Без `--allow-partial` збірка зупиняється, якщо є порожні рядки. З ним вони лишаються англійською.
- Лапки в тексті пайплайн екранує сам, а не ховає в плейсхолдери.
- Кеш у JSONL, а не SQLite: вбудований Python SDK може не мати sqlite3.
