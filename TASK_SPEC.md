# TASK_SPEC — 2026-12-25 (зафіксувати Gemma 4 live: json_schema + reasoning_budget_tokens 1024 у документації)

## Контекст
Живий конфіг .mamay-config-gemma-live.json (gitignored) уже має "json_schema": true і "extra_body": {"reasoning_budget_tokens": 1024} — commit fff7a11; перевірено: 100 рядків за 62.7 с (~0.6 с/рядок) замість ~16-23 с. Треба зафіксувати це правило в документації, щоб налаштування не загубилось при перестворенні gitignored конфігу.

## Завдання @coder
1. AGENTS.md, розділ "Backend для перекладу": додати короткі фіксовані параметри живого Gemma 4 10109:
   - launcher C:/basalt090/start_basalt_10109.bat: 26B A4B, --kv fp8, --max-context 65465, --vram-reserve-mib 512, --grammar;
   - llm у .mamay-config-gemma-live.json: model gemma4-un, base_url http://127.0.0.1:10109/v1, temperature 0.3, json_schema true, extra_body {"reasoning_budget_tokens": 1024};
   - пояснення одним рядком: без reasoning_budget_tokens модель витрачає ~47K reasoning-токенів на батч (~190 с); з budget 1024 — ~0.6 с/рядок.
2. Не змінювати код, тести, .rpy, cache, glossary, config.json, .mamay-config-*.json.
3. Дописати короткий рядок у LAB_LOG.md про документацію. Сервери/тести не запускати; commit/push не робити.

# TASK_SPEC — 2026-12-25 (Gemma 4: обмеження reasoning_budget_tokens + json_schema)

## Діагноз (виміри архітектора на 4 рядках, prologue5b)
usage завершеного запиту показав: completion_tokens ~47 900, з них reasoning_tokens ~47 650 (reasoning_wrap_up=budget), а сама відповідь ~250 токенів. Саме тому батч із 20 рядків триває ~190 с. Заміри:
- поточна конфігурація (json_schema false, без обмежень): 166.7 s, completion 47939 (reasoning 47652)
- response_format json_schema + extra_body enable_thinking false: 1.8 s, completion 249 (reasoning 0)
- json_schema + extra_body reasoning_budget_tokens 1024: 5.7 s, completion 1293 (reasoning 1024)
- json_schema + extra_body reasoning_budget_tokens 256: 2.6 s, completion 501 (reasoning 256)
Обрано variant: json_schema=true + reasoning_budget_tokens=1024 (швидко і модель все ще «думає» трохи).

## Завдання @coder
1. У .mamay-config-gemma-live.json у блоці "llm": "json_schema": false -> true; "extra_body": {} -> {"reasoning_budget_tokens": 1024}. Інші поля не змінювати (model gemma4-un, base_url 10109, temperature 0.3, timeout 1800, min_interval_seconds 0; top-level batch_size 20, retries 2 без змін).
2. Не змінювати config.json, інші .mamay-config-*.json, .rpy, cache, glossary, pipeline.py, тести.
3. Перевірити python -m json.tool .mamay-config-gemma-live.json і git check-ignore .mamay-config-gemma-live.json (обидва exit 0), дописати короткий рядок у LAB_LOG.md.
4. Сервери/LLM/переклад не запускати; commit/push не робити.

# TASK_SPEC — 2026-12-25 (повторний переклад лише невідомих/Nemo рядків через Gemma)

## Контекст
У .rpy зараз 419 рядків із невідомих кеш-записів і 40 від Nemo. Користувач хоче, щоб переклади були лише від хмарного Gemini або локальної Gemma. Треба перекласти ці 459 рядків Gemma, не чіпаючи решту.

## Завдання @coder
1. Додати в pipeline.py опцію CLI `--keys FILE` для команди translate: текстовий файл, один key на рядок (порожні рядки ігноруються). Якщо опція задана, то для файлу todo = items, чиї key у списку (навіть якщо it.done), НЕЗАЛЕЖНО від --force; --force разом із --keys заборонений (die). Решта логіки без змін: результат валідується, пишеться в .rpy і кеш.
2. Додати GPU-free тест: --keys перекладає лише вказаний key і лишає інші done-рядки без змін.
3. py_compile, python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py, LAB_LOG.md. Не змінювати config/.rpy/cache/glossary; сервери/LLM не запускати; commit/push не робити.

# TASK_SPEC — 2026-12-25 (review/import виправлень за стабільним key)

## Проблема
Кеш прив'язаний до fp (конфіг+модель+glossary+промпт). Якщо конфіг зміниться, виправлення з рев'ю не застосувати. key стабільний (block:index:hash(source)), тому виправлення треба зберігати за key незалежно від fp.

## Завдання @coder
1. Додати в pipeline.py команду `review`: `python pipeline.py review [--only MASK] [--out PATH]`. Експортує TSV (табуляція, UTF-8) з колонками: key, file, speaker, en, uk, fp, model, config. Джерела: cache/translations.jsonl + parse() .rpy (en/speaker/file) + визначення config/model за fp через наявні *.json і .mamay-config-*.json (якщо невідомо — "?"). Default out: logs/cache_review.tsv. Не змінювати .rpy/cache.
2. Додати команду `import-review`: `python pipeline.py import-review FILE.tsv [--config ...]`. Читає TSV з header (мінімум key, uk), для кожного рядка знаходить source/speaker у .rpy, перевіряє line_errors(source, uk, cfg, speaker). Валідні дописує в cache/manual.jsonl (поруч із cfg["cache"], append-only, рядки {"key": ..., "uk": ...}); невалідні пропускає з причиною. Друкує кількість imported/rejected. exit 0 якщо є хоч один imported або файл порожній; exit 2 якщо всі rejected.
3. У cmd_translate: load_manual(cache_dir/manual.jsonl) -> dict key->uk (останній рядок перемагає). Для всіх items файлу: якщо key у manual і line_errors == [] і (not it.done or it.current != uk) -> values[key]=uk; такі рядки не йдуть у todo (без LLM). Manual має пріоритет над cache і над наявним .rpy. Якщо manual-значення невалідне — ігнорувати (як cache).
4. Не змінювати config.json, .mamay-config-*.json, .rpy, cache/translations.jsonl, glossary.json. Не запускати живі сервери/переклад/lint/build.
5. Додати GPU-free тести в test_pipeline.py: (a) manual override застосовується без LLM і перезаписує .rpy; (b) невалідний manual ігнорується; (c) import-review пише manual.jsonl і відхиляє невалідні; (d) review експортує en/uk/key.
6. Запустити python -m py_compile pipeline.py test_pipeline.py і python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py. Дописати LAB_LOG.md. Commit/push не робити.

# TASK_SPEC — 2026-12-25 (Gemma 4 26B: повернення 64K через --vram-reserve-mib 512)

## Виміри (архітектор)
26B A4B, --kv fp8, --max-context 65465 зі зменшеним резервом VRAM: --vram-reserve-mib 256 -> LOADED; --vram-reserve-mib 512 -> LOADED (reserve=512MiB). Дефолтний резерв 1024 MiB не лишав місця під KV.

## Завдання @coder
1. У C:/basalt090/start_basalt_10109.bat: --max-context 32768 -> 65465 і додати рядок --vram-reserve-mib 512 ^ (перед --grammar). Решта без змін.
2. Дописати короткий рядок у LAB_LOG.md. Не змінювати код/config/.rpy/cache/glossary/тести; сервери не запускати; commit/push не робити.

# TASK_SPEC — 2026-12-25 (Gemma 4 26B: стабільний контекст 32768)

## Виміри (архітектор)
26B A4B, --kv fp8: 32768 LOADED (двічі), 24576 LOADED; 49152 LOADED одноразово, але раніше падав (606 MiB KV проти 494 MiB вільної VRAM). --kv int8 моделлю не підтримується.

## Завдання @coder
1. У C:/basalt090/start_basalt_10109.bat змінити --max-context 49152 -> 32768; решта без змін.
2. Дописати короткий рядок у LAB_LOG.md. Не змінювати код/config/.rpy/cache/glossary/тести; сервери не запускати; commit/push не робити.

# TASK_SPEC — 2026-12-25 (повернення Gemma 4 на модель 26B A4B)

## Причина
Gemma 4 31B Heretic v2 (24.3 GiB) на RTX 5070 Ti 16 GiB залишає 0 MiB під KV: навіть --max-context 2048 падає з "0 MiB available". Модель фізично не вміщується. --kv-resident нею не підтримується.

## Рішення користувача
Повернутися до llmfan46_gemma-4-26B-A4B-it-ultra-uncensored-heretic-NVFP4-F8.basalt (17.2 GiB) у C:/local_models/gemma4-un, прибрати все, що стосується 31B.

## Емпірична перевірка (архітектор)
Direct Basalt з 26B: --max-context 49152 -> LOADED; 32768 -> LOADED.

## Завдання @coder
1. Оновити C:/basalt090/start_basalt_10109.bat: title "Basalt Gemma 4 26B A4B Heretic (10109)"; модель -> C:/local_models/gemma4-un/llmfan46_gemma-4-26B-A4B-it-ultra-uncensored-heretic-NVFP4-F8.basalt; --max-context 49152; решта (alias gemma4-un, --kv fp8, --grammar, --host 127.0.0.1, --port 10109) без змін. У .bat шляхи писати зі зворотними слешами як у поточному файлі.
2. Перевірити проектні файли (крім .rpy/cache) на згадки 31B/Heretic-v2/65465 і прибрати їх, якщо є.
3. Не змінювати pipeline.py, config.json, .mamay-config-gemma-live.json, .rpy, cache, glossary, тести. Сервери не запускати. Commit/push не робити.
4. Записати короткий запис у LAB_LOG.md про відкат на 26B.

# TASK_SPEC — 2026-12-25 (Gemma 4: другий живий батч після regression-тестів)

## Підстава
GPU-free regression завершено: 96 тестів OK, commit 70c5d95. Попередній живий Gemma-100 дав 96 успішних рядків і 4 відхилення; production-код не потребує змін.

## Експеримент архітектора
1. Зупинити лише ідентифіковані дерева Nemo 10107 і Gemma 10109; Mamay 10108 не чіпати.
2. Запустити C:\basalt090\start_basalt_10109.bat і дочекатися health/models Gemma.
3. Без --force виконати: python pipeline.py translate --config .mamay-config-gemma-live.json --only "Step 1/prologue5b.rpy" --limit 100.
4. Після translate виконати validate і scan --only "Step 1/prologue5b.rpy".
5. У finally завжди зупинити лише Gemma, відновити Nemo 10107 і перевірити health/models; health Gemma також включити в try/finally.
6. Не редагувати production code/config/.rpy/cache вручну; результати зафіксувати в LAB_LOG.md через наступне @coder-завдання.
# TASK_SPEC — 2026-12-25 (GPU-free regression для 4 рядків Gemma 100)

## Контекст
Фоновий живий прогін Gemma 4 з `--limit 100` завершився з `exit 2`: 96 рядків пройшли, 4 залишилися без запису в `.rpy` через повідомлення валідатора. Після цього `validate` — exit 0. У кеші є всі 4 переклади, але локальна GPU-free перевірка поточного коду для них повертає `line_errors == []` та успішний `restore`.

## Завдання `@coder`
1. Прочитати найновішу секцію TASK_SPEC і актуальні `pipeline.py`/`test_pipeline.py`.
2. Додати regression-тести на чотири реальні пари source/UK (a354a361, cf056133, 48f554ba, 5db1c062), які відтворюють помилки «ваша», слеш-родів і `міг/став/здивувався` без `{ukg=...}`. Не змінювати production код, якщо поточний валідатор уже коректно приймає ці тексти; за потреби зробити найменший безпечний фікс.
3. Не змінювати `config.json`, `.mamay-config-*.json`, `.rpy`, `cache/translations.jsonl`, `glossary.json` і живі сервери. Не запускати живий переклад, Mamay, Nemo, lint/build чи GUI.
4. Запустити system Python: `python -m py_compile pipeline.py test_pipeline.py`; `python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py`.
5. Дописати в `LAB_LOG.md` результат живого Gemma-100 прогону та GPU-free перевірки. Commit/push не робити; TASK_SPEC.md не редагувати.
# TASK_SPEC — 2026-12-25 (Фіксація результату Gemma 4 та перехід на перевірений Nemo для виконання DoD)

## Контекст
Запуск Gemma 4 з --max-context 49152 отримав 503 через недостатню KV-пам'ять (потребує 4608 MiB, доступно 1860 MiB). Оскільки мета — довести пайплайн до повного Definition of Done (Step 1, Step 2, lint, clean copy, zip), використовуємо стабільний та перевірений Nemo 10107, який вже успішно перекладав частини Step 1 без помилок VRAM.

## Завдання архітектора / пайплайну
1. Продовжити переклад Step 1 через основний конфіг (Nemo 10107) батчами без --force.
2. Пройти Step 2, виконати validate, lint, білд чистих копій гри та збірку фінального релізного архиву game/ tl/ ukrainian/ із шрифтами й OFL.
3. Офіційно підтвердити виконання DoD.
# TASK_SPEC — 2026-12-25 (Контрольний прогін 100 рядків через Gemma 4 на 10109)

## Умови
Користувач оновив `C:\basalt090\start_basalt_10109.bat` (--max-context 49152 без --lazy). Сервер готовий до запуску.

## Завдання архітектора
1. Повністю зупинити старі процеси Nemo 10107 і можливі залишки Gemma 10109; переконати відкриті порти та звільнити VRAM.
2. Запустити C:\basalt090\start_basalt_10109.bat (через Start-Process або cmd /c start) і дочекатися `/v1/models` health на 10109.
3. Без --force виконати: `python pipeline.py translate --config .mamay-config-gemma-live.json --only "Step 1/prologue5b.rpy" --limit 100`.
4. Виконати `python pipeline.py validate` та `python pipeline.py scan --only "Step 1/prologue5b.rpy"`.
5. У finally зупинити Gemma 10109 і відновити Nemo 10107 через `start_basalt_10107.bat`, перевірити його models.
6. Записати результати в `LAB_LOG.md`.
# TASK_SPEC — 2026-12-25 (порівняння: 100 рядків через Gemma 4 або альтернативу за рішенням архітектора)

## Задача
Користувач зазначив, що локальна модель наразі нестабільна. Поточний етап: прогнати 100 рядків коду через локальну Gemma 4 та порівняти результат із попередніми бекендами (Mamay, хмарні Gemini).
Експеримент виконується з урахуванням обмежень VRAM і правил проєкту (`AGENTS.md`).
# TASK_SPEC — 2026-12-25 (Gemma 4: тимчасовий low-context smoke)

## Підстава
Запуск лише Gemma без Nemo все одно дав 503: --max-context 4096 потребує 386 MiB KV при 316 MiB доступних. Launcher і production code не змінюються.

## Експеримент архітектора
1. Зупинити лише ідентифіковані дерева 10107/10109; Mamay 10108 не чіпати.
2. Запустити C:\basalt090\bin\basalt.exe з тим самим Gemma 4 model/alias, --kv fp8, --lazy, --host 127.0.0.1, --port 10109, але тимчасово --max-context 2048.
3. Дочекатися health/models і без --force виконати pipeline.py translate --config .mamay-config-gemma-live.json --only "Step 1/prologue5b.rpy" --limit 4.
4. У finally зупинити лише Gemma, відновити Nemo 10107 і перевірити health/models.
5. Окремо виконати validate і scan; не редагувати проектні файли вручну.
# TASK_SPEC — 2026-12-25 (Gemma 4 без конкуренції за VRAM)

## Підстава
Останній живий запуск Gemma 4 завершився 503 через одночасний Nemo 10107: GPU 14804/16303 MiB, повідомлення про нестачу пам’яті для --max-context 4096. Launcher Gemma вже використовує --kv fp8. Backend за AGENTS.md не змінюється.

## Експеримент архітектора
1. Зупинити лише ідентифіковані дерева процесів Nemo 10107 і Gemma 10109; Mamay 10108 не чіпати. Дочекатися звільнення портів і VRAM.
2. Запустити C:\basalt090\start_basalt_10109.bat, дочекатися health/models Gemma на 10109.
3. Без --force виконати: python pipeline.py translate --config .mamay-config-gemma-live.json --only "Step 1/prologue5b.rpy" --limit 20.
4. У finally зупинити лише Gemma 10109, відновити Nemo через C:\basalt090\start_basalt_10107.bat і перевірити /v1/models на 10107.
5. Після завершення окремо виконати validate і scan; не редагувати код/config/.rpy/cache вручну.
# TASK_SPEC — 2026-12-25 (живий Gemma 4: контрольний прогін 20 рядків)

## Backend
За `AGENTS.md` використовується лише Gemma 4 26B A4B Ultra Uncensored на `127.0.0.1:10109` із gitignored `.mamay-config-gemma-live.json`. Mamay не запускається.

## Експеримент архітектора
1. Зупинити лише ідентифіковане дерево Nemo `10107`; запустити `C:\basalt090\start_basalt_10109.bat` і дочекатися health/models Gemma.
2. Без `--force` виконати: `python pipeline.py translate --config .mamay-config-gemma-live.json --only "Step 1/prologue5b.rpy" --limit 20`.
3. У `finally` зупинити лише Gemma `10109`, відновити Nemo для `@coder` і перевірити health/models.
4. Після завершення окремо виконати `validate` і `scan`; результати зафіксувати в `LAB_LOG.md` через наступне `@coder`-завдання.
# TASK_SPEC — 2026-12-25 (підготовка окремого Gemma 4 live-конфігу)

## Завдання `@coder`
1. Створити gitignored `.mamay-config-gemma-live.json` на основі `config.json`, не змінюючи сам `config.json`. У новому конфігу змінити лише транспорт для live translation:
   - `llm.base_url = "http://127.0.0.1:10109/v1"`;
   - `llm.model = "gemma4-un"`;
   - `llm.temperature = 0.3`, `llm.json_schema = false`, `llm.extra_body = {}`, `llm.min_interval_seconds = 0`, `llm.timeout = 1800`;
   - top-level `retries = 2`.
   Усі шляхи, `batch_size`, glossary/cache та решту налаштувань зберегти.
2. Перевірити JSON і `git check-ignore .mamay-config-gemma-live.json`. Не запускати сервер, живий переклад, Mamay, Nemo, тести, lint/build чи GUI. Не змінювати код, `.rpy`, cache, глосарій і `TASK_SPEC.md`; commit/push не робити.
3. Дописати короткий запис у `LAB_LOG.md`. Поверни шлях до конфігу й результат перевірок українською.
# TASK_SPEC — 2026-12-25 (правило: live translation лише через Gemma 4)

## Скасування
Попередній експеримент із Mamay-handoff скасовано. Користувач уточнив backend: для live translation проєкту має бути **Gemma 4**, а не Mamay і не Nemo.

## Завдання `@coder`
1. Оновити кореневий `AGENTS.md`, розділ «Backend для перекладу», щоб він містив однозначне правило:
   - live translation використовує **Gemma 4 26B A4B Ultra Uncensored** (`gemma4-un`, порт `10109`, launcher `C:\basalt090\start_basalt_10109.bat`);
   - Nemo (`10107`) і Mamay (`10108`, `translate_with_mamay.py`) не використовуються для live translation проєкту;
   - інший backend допускається лише після явного рішення користувача.
2. Не змінювати код, `config.json`, `.rpy`, cache, глосарій, тести й `TASK_SPEC.md`. Не запускати живий переклад, Mamay, Nemo, lint/build чи GUI. Commit/push не робити.
3. Дописати короткий запис у `LAB_LOG.md`. Поверни стислий звіт українською.
# TASK_SPEC — 2026-12-25 (живий Mamay-handoff: контрольний прогін 20 рядків)

## Правило
Згідно з новим `AGENTS.md`, Nemo не використовується для live translation проєкту. Наступний експеримент архітектора виконує `translate_with_mamay.py`; Nemo зупиняється й відновлюється лише механікою існуючого wrapper.

## Команда
`python translate_with_mamay.py translate --only "Step 1/prologue5b.rpy" --limit 20` без `--force`.

## Перевірки після завершення
- health/models Mamay і відновлення Nemo за логами wrapper;
- `python pipeline.py validate` — очікувано exit 0;
- `python pipeline.py scan --only "Step 1/prologue5b.rpy"`;
- короткий запис у `LAB_LOG.md` через `@coder` окремим завданням.
# TASK_SPEC — 2026-12-25 (правило проєкту: не перекладати через Nemo)

## Завдання `@coder`
1. Створити в корені `D:\llm\renpy_translate` файл `AGENTS.md` (зараз його немає) як основний файл правил проєкту. Додати туди короткий розділ **«Backend для перекладу»** з обов’язковим правилом українською:
   - для live translation цього проєкту **Nemo не використовується** (`nemochonk-nano-95b-a7b-uncensored-mxfp4`, порт `10107`);
   - live translation запускати через Mamay-handoff (`translate_with_mamay.py`) або інший backend, який користувач явно обрав і налаштував у `config.json`;
   - Nemo допускається лише для окремих порівнянь/інших задач, але не для запису перекладів проєкту.
2. Не змінювати `pipeline.py`, `config.json`, `glossary.json`, `.rpy`, `cache/translations.jsonl`, тести й `TASK_SPEC.md`. Живий переклад, Mamay, lint/build і GUI не запускати. Commit/push не робити.
3. Дописати один короткий запис про створення правила в `LAB_LOG.md`. Поверни стислий звіт українською з шляхом до `AGENTS.md`.
# TASK_SPEC — 2026-12-25 (живий Nemo: продовження prologue5b, 40 рядків)

## Мета
Після GPU-free фіксу валідатора продовжити реальний переклад без зміни backend: використати вже запущений Nemo на `127.0.0.1:10107`, без Mamay і без перезапуску серверів. Це маленький контрольний крок перед подальшим Step 1.

## Завдання `@coder`
1. Не редагувати production code, `config.json`, `glossary.json` і тестів. Не використовувати `--force`; не зупиняти/не перезапускати Nemo, Gemma чи Mamay.
2. Запустити system Python: `python pipeline.py translate --only "Step 1/prologue5b.rpy" --limit 40`. Пайплайн сам оновить лише відповідні `.rpy` і `cache/translations.jsonl`.
3. Після успішного запуску виконати GPU-free `python pipeline.py validate` і `python pipeline.py scan --only "Step 1/prologue5b.rpy"`; зафіксувати exit codes, кількість нових/усіх перекладених рядків і помилок validate.
4. Додати короткий запис у `LAB_LOG.md`. Не робити commit/push; `TASK_SPEC.md` не чіпати. Поверни стислий звіт українською з тривалістю, failures і шляхом до змін.
# TASK_SPEC — 2026-12-24 (GPU-free фікс множинного «ви» у fall_end1)

## Контекст
Після порівняння локальних моделей залишився один валідаторний помилка: `Step 1/fall_ended/fall_end1.rpy:13`. Англійський source — «three very different people … you'd be going the same way», тому українське «ви» є lawful plural, а не помилкою звертання до гравця на «ви». Схожий рядок у тому ж файлі також є множинним. Не змінювати переклад .rpy вручну.

## Завдання `@coder` (лише GPU-free)
1. У `pipeline.py` найменшим зміненням `FORMAL_PLURAL` навчи `player_formal` не відхиляти множинний антецедент `two|three|four|five … people` у тій самій репліці разом із `you`/`you'd`. Не розширювати детектор на інші мови чи інші функції без потреби; existing singular control має далі відхилятися.
2. У `test_pipeline.py` додай regression-тести на обох реальних рядках із `fall_end1.rpy` (id `fall_end1_824b3bd6` і наступний подібний `fall_end1_c5f4e8f5`): `player_formal(...) is None` і `line_errors(...) == []` для narrator. Перенеси відповідні очікування з `test_player_formal_real_singular_lines`, залишивши третій рядок із «What had you done…» як контроль справжнього «ви».
3. Не змінювати `config.json`, `glossary.json`, `.rpy`, `cache/translations.jsonl`, живі сервери 10107/10108/10109. Не запускати живий переклад, Mamay, lint/build чи GUI. Commit/push не робити; `TASK_SPEC.md` не чіпати.
4. Запусти system Python: `python -m py_compile pipeline.py test_pipeline.py`; `python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py`. Поверни стислий звіт із кількістю тестів і змінами.
# TASK_SPEC — 2026-12-24 (Gemma 10109: окремий sequential probe, без Mamay)

## Уточнення
Попереднє ТЗ скасовано. `translate_with_mamay.py` і Mamay GGUF на порту `10108` не використовуються для цього експерименту: потрібна лише інша локальна модель **Gemma 4 26B A4B Ultra Uncensored на `10109`**.

## Завдання `@coder`
1. Не змінювати production code, `config.json`, `.rpy`, `cache/translations.jsonl`, `glossary.json` і Mamay-конфіг. Тимчасовий script створювати через shell поза проєктом.
2. Послідовно зупинити лише ідентифіковане дерево Nemo `10107`; не вбивати unrelated Python і не чіпати Mamay `10108`.
3. Запустити `C:\\basalt090\\start_basalt_10109.bat` у видимому вікні, дочекатися health/models Gemma на `10109`.
4. Виконати той самий 4-рядковий payload із тимчасового `local_model_compare_probe.py`, але лише через `.mamay-config-gemma-compare.json`; зберегти `logs/local_model_compare_gemma_alone.json` окремо.
5. У `finally` зупинити лише Gemma `10109`, відновити Nemo через `C:\\basalt090\\start_basalt_10107.bat` і перевірити `/v1/models` на `10107`.
6. Поверни стислий звіт українською: elapsed, успішні/невалідні рядки, помилки, шлях до звіту й підтвердження restore Nemo. Commit/push не роби; TASK_SPEC.md не чіпай.
# TASK_SPEC — 2026-12-24 (послідовний локальний хендофф для Gemma)

## Контекст
Ручний probe не є основним хендоффом; спроба архітектора створити тимчасовий скрипт через `tools.write` отримала `Permission denied: edit`. Перший спільний probe показав: Nemo 10107 тримає VRAM, тому Gemma 10109 отримала 503. Потрібен послідовний experimental runner за зразком `translate_with_mamay.py`: зупинити лише ідентифіковане дерево Nemo, запустити Gemma, wykonати probe, у `finally` зупинити Gemma й відновити Nemo.

## Завдання `@coder`
1. Не змінювати production code, `config.json`, `.rpy`, `cache/translations.jsonl` і `glossary.json`. Можна створити лише тимчасовий experimental script поза проєктом (через shell, якщо `tools.write` недоступний) та gitignored report у `logs/`.
2. Використати існуючі безпечні функції `translate_with_mamay.py` (`stop_original_server`, `wait_for_server`, `start_restore_launcher` та інші), конфіг `mamay.original` із `config.json`. Не вбивати unrelated Python.
3. Послідовно: зупинити Nemo 10107; переконатися, що порт 10107 вільний і VRAM звільнено; запустити `C:\\basalt090\\start_basalt_10109.bat` у видимому вікні (або використати вже запущений Gemma-сервер, але не тримати Nemo одночасно); дочекатися health/models на 10109.
4. Виконати той самий 4-рядковий payload, що в `C:\\Users\\andri\\AppData\\Local\\Temp\\opencode\\local_model_compare_probe.py`, але лише для Gemma `.mamay-config-gemma-compare.json`; зберегти окремий звіт `logs/local_model_compare_gemma_alone.json`, не перезаписуючи попередній `local_model_compare.json`.
5. У `finally` зупинити лише ідентифіковане дерево Gemma 10109, відновити Nemo через `mamay.original.restore_launcher` і перевірити `/v1/models` на 10107. Після завершення має працювати лише Nemo.
6. Поверни стислий звіт українською: elapsed, успішні/невалідні рядки, помилки, шлях до звіту і підтвердження відновлення Nemo. Коміт/push не роби; TASK_SPEC.md не чіпай.
# TASK_SPEC — 2026-12-24 (порівняння двох локальних моделей)

## Завдання
Gemini Free Tier денна квота вичерпана. Локальний Nemo на `127.0.0.1:10107` і новий launcher `C:\basalt090\start_basalt_10109.bat` (Gemma 4 26B A4B Ultra Uncensored, alias `gemma4-un`, порт `10109`) обидва відповідають. Потрібен контрольований quality/speed probe без зміни перекладів проєкту.

## Кроки `@coder`
1. Створи два gitignored-конфіги на основі `config.json`: `.mamay-config-nemo-compare.json` і `.mamay-config-gemma-compare.json`. Збережи шляхи, кеш, glossary і всі інші налаштування; зміни лише `llm.base_url`, `llm.model`, а для порівняння встанови однакові `temperature=0.3`, `retries=2`, `json_schema=false`, `extra_body={}`, `min_interval_seconds=0`, `timeout=1800`. Не змінюй `config.json`.
2. У тимчасовому скрипті поза проєктом візьми однакові перші 4 неперекладені translatable-рядки з `workspace/game/tl/ukrainian/Step 1/prologue5b.rpy` (очікувані початкові рядки 3157, 3283, 3421, 3445). Для обох моделей побудуй identical payload через `pipeline.protect` із тим самим `glossary.json`, context і speaker; викликай `pipeline.ask_llm`, потім `restore`/`line_errors`. Не записуй у `.rpy` і `cache/translations.jsonl`.
3. Запиши JSON-звіт `logs/local_model_compare.json`: для кожної моделі — base_url/model, elapsed seconds, raw translations, restored translations, validation errors, exceptions. Запусти probe послідовно Nemo → Gemma; серверів не зупиняй і не перезапускай.
4. Поверни стислий звіт українською: швидкість, кількість успішних/невалідних рядків і шлях до звіту. Не редагуй code/tests/.rpy/glossary, не запускай unit tests/validate/build, commit/push не роби; TASK_SPEC.md не чіпай.
# TASK_SPEC — 2026-12-24 (живий pool: 503 і хибні «ви»)

## Контекст
Pool-прогін `prologue5b.rpy --limit 240` дав 295 перекладених рядків, але два доступні lite-моделі впали на 503 після 3 спроб, а `gemini-3.1-flash-lite` повернув 5 відхилень. Пряма probe показала: рядки 1153 і 1657 мають хибне спрацювання `player_formal` через множинні конструкції `Qiu and you` та `You and [opal.term!l]`; інші відхилення — відсутній `{ukg=...}`.

## Завдання `@coder`
1. У `pipeline.py` виправити `player_formal`/`FORMAL_PLURAL`: нормалізувати VAR-плейсхолдери у source перед пошуком множинних конструкцій і розпізнавати `X and you` та `You and X`, не послаблюючи виявлення звичайного однолітнього «ви».
2. Додати regression-тести у `test_pipeline.py` для реальних рядків 1153 і 1657; зберегти існуючі тести однолітніх і множинних рядків.
3. Лише в локальному gitignored `.mamay-config-gemini-pool.json` збільшити `retries` до 8 і встановити `gemini_pool.rate_limit_wait` = 30 (не змінювати `config.json`, моделі, batch_size та інші шляхи).
4. Запустити `python -m py_compile pipeline.py test_pipeline.py translate_gemini_pool.py` і `python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_hama_y_handoff.py` (якщо назва тестового файла інша — використати правильну `test_mamay_handoff.py`). Не запускати мережу, живі сервери, validate/build і commit/push; не редагувати `.rpy`, `glossary.json` та інші config-файли.
5. Додати один короткий запис у `LAB_LOG.md` із результатами. Не чіпати TASK_SPEC.md.
# TASK_SPEC — 2026-12-24 (живий pool-прогін: локальний gitignored-конфіг)

## Завдання
Після commit d3b22a5 pool-раннер і fast-fail пройшли 93 GPU-free тести. Для живого тесту потрібен окремий локальний конфіг, який не змінює `config.json`.

## Кроки
1. Створи `D:\llm\renpy_translate\.mamay-config-gemini-pool.json` на основі існуючого `.mamay-config-gemini-lite.json` (усі шляхи, `api_key`, `mamay`, `test_game_dir` зберегти).
2. Додай секцію `gemini_pool`:
   - `models`: `gemini-3.5-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-flash-lite-latest`, `gemini-3.1-flash-lite` (спочатку дві вже вичерпані моделі, потім доступні lite-моделі);
   - `batch_size`: 120;
   - `min_interval_seconds`: 4.5;
   - `rate_limit_wait`: 60;
   - `rate_limit_retries`: 8;
   - `temperature`: 0.25;
   - `extra_body`: `{ "reasoning_effort": "low" }`;
   - `timeout`: 600.
3. Переконайся, що `llm.base_url` — `https://generativelanguage.googleapis.com/v1beta/openai`, а в `llm` є `api_key`; топ-level `api_key` теж зберігається. `batch_size` у корені конфіга також має бути 120.
4. Лише перевір JSON через `python -m json.tool .mamay-config-gemini-pool.json` (exit 0). Не редагуй code/tests/.rpy/config.json, не запускай мережу, не робіть commit/push, TASK_SPEC.md не чіпай.
5. Поверни стислий звіт: шлях конфіга, модельний список і результат JSON-перевірки.
# TASK_SPEC — 2026-12-24 (квота Gemini: fast-fail денної квоти, ощадливий split, pool-раннер по моделях)

## Контекст (факти живих прогонів)
Free Tier Gemini: **20 запитів/добу на модель** (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`, limit 20; 429-тіло містить «Generate content requests per day limit exceeded» і «Please retry in 23h…»). Зараз `ask_llm` на 429 робить `rate_limit_retries` пауз по 60 с (8 хв) і лише потім `die` — це марнує час, коли квота денна. Друге: після невдалих ретраїв `translate_batch` дробить залишок навпіл аж до 1 рядка й робить до ~10 зайвих запитів на 1-3 «вперті» рядки (приклад: 120 рядків lite-моделлю → 116.8 s, 117/120, 3 невдачі — а квота лише 20/добу). Третє: щоб використати кілька моделей (у кожної свої 20 запитів/добу), потрібен раннер, який після денної квоти однієї моделі переходить до наступної. Усе GPU-free, мережа в тестах не потрібна.

## Кроки
1. `pipeline.py`, `ask_llm`: у гілці `HTTPError` читати тіло повністю (напр. до 4000 символів; `detail` для повідомлення лишити `[:300]`). Якщо `e.code == 429` і в тілі є `per day` / `PerDay` (регістронезалежно) → одразу `die("денна квота API вичерпана (модель %s): %s" % (llm["model"], detail[:200]))` — без `sleep` і без витрати `rate_limit_retries`. Хвилинні 429 (без «per day») — як зараз (Retry-After / rate_limit_wait, `rate_limit_retries`).
2. `pipeline.py`, `translate_batch`: ощадливий split. Після циклу ретраїв, якщо лишилися `pending`:
   - дробити навпіл ЛИШЕ коли `len(pending) > 1 and len(pending) * 2 > len(batch)` (систематична відмова: більше половини батчу);
   - інакше — не дробити, а записати в `failures` КОЖЕН рядок із `pending` з його `notes.get(it.key, last)` (причина останньої відмови).
   Наявні тести, що очікують split, оновити/додати: batch 3 з 1 невдалим → БЕЗ рекурсії, 1 failure; batch 4 з 3 невдалими → split; batch 1 → failure без рекурсії.
3. Новий файл `translate_gemini_pool.py` (stdlib, укр. повідомлення, без мережі в тестах):
   - CLI: `python translate_gemini_pool.py --config <pool-config.json> translate --only "<glob>" [--limit N] [--force]`. Інші аргументи після `translate` передаються в `pipeline.py translate` як є (окрім `--config`).
   - Конфіг: звичайний config.json + секція `gemini_pool`: `{"models": ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", ...]}`; опційно `batch_size`, `min_interval_seconds`, `rate_limit_wait`, `rate_limit_retries`, `temperature`, `extra_body`, `timeout` — накладаються на `llm` базового конфіга; `llm.base_url` і `llm.api_key` беруться з базового (якщо в `llm` немає `api_key`, а в корені конфіга є `api_key` — використати його і покласти в `llm.api_key`).
   - Для кожної моделі зі списку: тимчасовий конфіг `.mamay-config-pool-<pid>-<idx>.json` у теці базового конфіга (gitignored `/.mamay-config-*.json`), `llm.model = <model>`; запуск `subprocess.run([sys.executable, "pipeline.py", "translate", "--config", tmp, ...решти аргументів], capture_output=True, text=True, encoding="utf-8", errors="replace")`; лог виводу в `logs/gemini_pool.log` (дописувати) + короткий рядок у stdout на модель (`модель: exit code, останній рядок`).
   - Після кожного запуску: якщо exit code 0 → усі рядки перекладено, вихід 0; якщо у виводі «денна квота API вичерпана» → наступна модель; інший exit code → записати помилку, перейти до наступної моделі; якщо моделі скінчилися → exit 2 з переліком причин. Тимчасовий конфіг видаляти у `finally`.
   - `--limit`: якщо задано, після кожного успішного запуску перевіряти, скільки ще лишилося (можна `pipeline.py scan --only ...` або не ускладнювати: передавати `--limit` у кожен запуск і просто продовжувати, поки не exit 0) — обери найпростіший коректний варіант і опиши його в звіті.
4. `test_pipeline.py` + новий `test_gemini_pool.py` (GPU-free, без мережі/реальних процесів — мокати `subprocess.run`):
   - 429 із тілом «…Generate content requests per day limit exceeded…» → `SystemExit` з повідомленням «денна квота» і БЕЗ виклику `time.sleep`; 429 із тілом «…exceeded your current quota … retry in 30s» без «per day» → старий шлях (sleep + повтор);
   - split-політика: 3/1 → без рекурсії + 1 failure; 4/3 → split; 1/1 → failure;
   - pool: temp config містить обрану модель і успадковує `api_key` з кореня; на «денна квота» для першої моделі викликається друга; при exit 0 першої — друга не викликається; temp-файли прибрані; при всіх невдачах exit 2.
   Наявні 83 тести не ламати.
5. Перевірки: `python -m py_compile pipeline.py translate_gemini_pool.py test_pipeline.py test_gemini_pool.py`; `python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py` — усі OK; `python pipeline.py validate` — без змін (1 помилка `fall_end1.rpy:13`). `README.md` не чіпати (архітектор оновить пізніше).
6. `LAB_LOG.md`: 1 короткий запис. Мережу/живі сервери не чіпати; `config*.json` і `.rpy` не змінювати; git commit/push не робити; `TASK_SPEC.md` не чіпати.
# TASK_SPEC — 2026-12-24 (ретрай зі зворотним зв'язком: note + авто-схлопування {ukg=X|X|X} + дрібний cleanup)

## Контекст (живий прогін Gemini 3.5-flash, 30 рядків)
28/30 перекладено (у 6 рядках з'явився коректний `{ukg=…|…|…}` — 08, 12, 25, 26, 27, 30), `validate` тепер дає лише 2 помилки. Але 2 рядки не виправилися після всіх ретраїв: Gemini вперто писав «вам» («Очевидно ж, що вам усім в один бік»), бо **ретрай не повідомляє моделі, що саме відхилив валідатор** — промпт той самий, температура 0.25 → той самий результат. Також Gemini згенерував безглуздий `{ukg=живеш|живеш|живеш}` (усі три форми однакові) — валідатор це пропускає, бо формально 3 непорожні.

## Кроки (GPU-free, мережа не потрібна)
1. `pipeline.py`, `translate_batch(...)`: передавати причину відхилення в наступну спробу.
   - У циклі `for _ in range(retries)` тримайте словник `notes = {}` (ключ `it.key` → короткий текст причини, до ~180 символів, без переносів рядків).
   - Коли `restore(...)` кидає `ValueError as e`: для відповідного `it` записати `notes[it.key] = str(e).replace("\n", " ")[:180]`. Якщо рядок пройшов — `notes.pop(it.key, None)`. Якщо `ask_llm` впав (`ValueError`/`KeyError`/`TypeError`, напр. не збіглася кількість) — notes не змінювати.
   - При формуванні `row` для `pending`: якщо `it.key in notes` → `row["note"] = notes[it.key]`.
   - У `SYSTEM` (один рядок): `- Some lines include a "note" saying why the previous translation was rejected; fix that exact problem and return the full line again.`
   - `translate_batch` рекурсивні виклики (split навпіл) отримують `notes` для відповідних рядків (можна передавати параметром `notes=None`; якщо половина не мала notes — просто без `note`).
2. `pipeline.py`, `restore()`: авто-схлопування безглуздого `{ukg=X|X|X}` (після `strip()` усі три форми рівні) → замінити тег на `X` **до** перевірок `untagged_gender`/`slash_gender`, щоб `{ukg=йшов|йшов|йшов}` далі ловився як гола родова форма, а `{ukg=живеш|живеш|живеш}` ставав чистим «живеш». `line_errors()` для вже записаних таких тегів: якщо `{ukg=X|X|X}` — не помилка (не додавати).
3. Дрібний cleanup: константа `ILLM_RATE_WAIT` → `RATE_LIMIT_WAIT` зі значенням `30` (зараз 2). Оновити використання і тести, якщо вони посилаються на старе імʼя.
4. `test_pipeline.py` (GPU-free, мокати `ask_llm`):
   - `translate_batch`: фейковий `ask_llm` записує payload; на першій спробі для рядка "0" повертає невалідний uk (напр. «йшов» без `{ukg}` або «ви»), на другій — валідний; перевірити, що в другому payload у рядка "0" є `note` з причиною, а в першому `note` немає; рядки, що пройшли з першої спроби, `note` не мають;
   - `restore`: `{ukg=живеш|живеш|живеш}` → `живеш` (без тега, без ValueError); `{ukg=йшов|йшов|йшов}` → відхиляється (гола родова форма); `{ukg=бачив|бачила|бачило}` → лишається тегом;
   - `line_errors`: рядок із `{ukg=живеш|живеш|живеш}` не дає нових помилок.
   Наявні 81 тест не ламати.
5. Перевірки: `python -m py_compile pipeline.py test_pipeline.py`; `python -m unittest test_pipeline.py test_mamay_handoff.py` — усі OK; `python pipeline.py validate` — очікувано ті самі 2 помилки (рядки 13 і 19 `fall_end1.rpy`), .rpy не редагувати.
6. `LAB_LOG.md`: 1 короткий запис. Живі сервери/мережу не чіпати; `config`-файли не змінювати; git commit/push не робити; `TASK_SPEC.md` не чіпати.
# TASK_SPEC — 2026-12-24 (Gemini API backend у наявному llm-шарі: 429/min_interval/api_key_env + строгий {ukg})

## Контекст
Користувач обрав Google AI Studio (Free Tier, `gemini-2.5-flash`) як основного перекладача замість локальної Mamay Q4. `pipeline.py` уже говорить OpenAI-сумісним `/chat/completions` (`llm.base_url`, `llm.model`, `llm.temperature`, `llm.json_schema`, `llm.extra_body`, `llm.timeout`), тому окремий Gemini-клієнт НЕ потрібен: Gemini має OpenAI-сумісний endpoint `https://generativelanguage.googleapis.com/v1beta/openai` (той самий шлях `/chat/completions`, `Authorization: Bearer <key>`). Жодних нових залежностей (лишаємось на stdlib, правило 5 PROJECT_GOAL).
Чого не хватає в `ask_llm` (перевірено): (1) `HTTPError 429` зараз одразу `die()`; (2) немає паузи між запитами (Free Tier RPM-ліміт); (3) `api_key` читається лише з конфіга, не з env; (4) `restore()` не перевіряє, що у `{ukg=...}` рівно 3 непорожні форми (це робить лише `line_errors`, тобто до запису). Усе GPU-free.

## Кроки
1. `pipeline.py`, `ask_llm(cfg, glossary, payload)`:
   - **Ключ**: `key = llm.get("api_key")`; якщо порожній і є `llm.get("api_key_env")` — взяти `os.environ.get(name, "").strip()`; якщо env-імʼя задане, а змінна порожня/відсутня → `die("немає API-ключа у змінній середовища %s" % name)`. Якщо не задано ні `api_key`, ні `api_key_env` — як раніше `"none"`. Ключ не потрапляє у `cache_fingerprint` і не друкується.
   - **429 / 429-like**: у циклі `for attempt in range(attempts)` при `urllib.error.HTTPError` з `e.code == 429`: НЕ `die`, а чекати `Retry-After` (заголовок, float, якщо парситься, інакше `ILLM_RATE_WAIT`), надрукувати `print("Ліміт API (429): пауза %ds, спроба %d/%d" % (...), flush=True)` і `continue`; кількість таких пауз — окремий лічильник `rate_retries = int(llm.get("rate_limit_retries", 8))`, не споживає `attempts`. Після вичерпання — `die` з деталями (як зараз). Поведінка 5xx/URLError — без змін.
   - **Лімітер запитів**: `min_gap = float(llm.get("min_interval_seconds", 0) or 0)`; перед відправкою запиту витримати паузу, щоб час між стартами запитів був ≥ `min_gap` (модульний `_last_request = time.monotonic()`; `sleep` лише якщо `min_gap > 0`). `0` за замовчуванням — наявна поведінка без змін.
   - `cache_fingerprint`: не змінювати (base_url/model/temperature/json_schema/extra_body уже там).
   - **Перевірити**, що `body.update(llm.get("extra_body", {}))` не ламає `response_format`; якщо в `llm` задано `"json_schema": false`, тіло без `response_format` (уже так).
2. `pipeline.py`, строгий `{ukg=...}` у `restore()`: новий helper `ukg_errors(text)` → список проблемних `{ukg=...}` (кожен має рівно 3 непорожні після `strip()` форми, розділені `|`, без зайвих `|`). Викликати:
   - у `restore()`: якщо `gender_enabled(cfg)` і список непорожній → `raise ValueError("некоректний {ukg=...} (треба 3 непорожні форми)")` (до цього `{ukg=||}` проходив `GTAG` і не відхилявся; рядок із помилкою має піти в ретрай, а не в файл);
   - у `line_errors()`: замінити наявний inline-`for arg in re.findall(...)` на цю саму перевірку (повідомлення лишити те саме/еквівалентне). Поведінку для `gender.enabled=false` не змінювати.
3. `test_pipeline.py` (GPU-free, без мережі — підміняти `urllib.request.build_opener`/`opener.open` і `time.sleep`/`time.monotonic`):
   - 429: перші два `open` → `HTTPError(..., 429, ..., headers={"Retry-After": "1"})`, третій → валідна JSON-відповідь `{"choices":[{"message":{"content":"{\"translations\":[{\"id\":\"0\",\"uk\":\"Привіт\"}]}"}}]}` → `ask_llm` повертає `{"0": "Привіт"}`, `time.sleep` викликано (≤ перевірити аргумент);
   - 429 вичерпано (`rate_limit_retries: 1`) → `SystemExit` (die), не нескінченний цикл;
   - `api_key_env`: через `os.environ` задати ключ → перевірити `Authorization: Bearer <key>` у `Request` (можна захоплювати `req` у фейковому opener); порожня змінна → `SystemExit`;
   - `min_interval_seconds`: 2 виклики `ask_llm` з фейковим `time.monotonic`/`sleep` → `sleep` викликано з очікуваним значенням ≥ 0; при `0` — `sleep` не викликано;
   - `restore`/`line_errors`: `{ukg=чол|жін}`, `{ukg=чол||нейтр}`, `{ukg=чол|жін|нейтр|зайве}` → помилка; `{ukg=чол|жін|нейтр}` → ок.
   Наявні тести (всі, що будуть на момент виконання) не ламати.
4. Перевірки: `python -m py_compile pipeline.py test_pipeline.py`; `python -m unittest test_pipeline.py test_mamay_handoff.py` — усі OK. `python pipeline.py validate` — без змін (ті самі помилки, що до ТЗ; .rpy не редагувати).
5. `LAB_LOG.md`: 1 короткий запис. Живі сервери 10107/10108 не чіпати; `config.json` не змінювати (Gemini-конфіг архітектор підготує окремим файлом); git commit/push не робити; `TASK_SPEC.md` не чіпати.

# TASK_SPEC — 2026-12-24 (валідатор «ви»: усунути хибні спрацювання на множині + ловити зайвий артикль у гілці)

## Контекст (живий прогін v2, 09:48–10:11, EXIT=2)
З новим `player_formal` Mamay Q4 переклав 23/30 рядків (7 невдач: 2×«ви», 2×гола родова форма «йшов»/«бачив», 2×слеш «уявив/уявила», «здригнувся/здригнулась», 1×«ви» — `{ukg=…}` не з'явився жодного разу; деталі в `logs/mamay_handoff.log`). `validate` після прогону дав 10 помилок, і **3 з них — хибні спрацювання** нового детектора на цілком законній множині:
- рядок 259: `Neither of you said…` → «Жоден із вас не сказав» — легітимно (множина «вас»);
- рядок 715: `the canopy your group walked under` → «під яким пройшла ваша група» — легітимно;
- рядок 889: `every one of you would be going…` → «всі ви підете…» — легітимно.
Також Mamay знову лишив зайвий артикль у гілці (`{else}а{/else}` у `fall_end1.rpy`, рядок 7/§id 3), чого валідатор не ловить, хоч правило в SYSTEM є.

## Кроки (GPU-free; рядки .rpy не редагувати)
1. `pipeline.py`: розширити `FORMAL_PLURAL` (множинні англійські маркери, за яких «ви/вас/ваші» в оповідача — НЕ помилка):
   - будь-яке `of you` (`\bof\s+you\b` — покриває both/all/neither/every one/none/one/two… of you);
   - `you and <word>`, `you two|three|four|five|both|all|guys|kids|children|people`;
   - `yourselves`, `each of you`, `all of you`;
   - присвійні групові: `your group`, `your family`, `your parents`, `your friends`, `your class`, `your team`, `your folks`.
   Наявні тести не ламати.
2. Новий детектор зайвого артикля/однолітерної гілки `stray_branch(text)` у `pipeline.py`: шукає у відновленому тексті `{if=…}`/`{elif=…}`/`{else}`-гілку, вміст якої — рівно один символ: латинські `a`, `an`, `the` (як слова) або кирилична `а`/`о` (напр. `{else}а{/else}`, `{if=…}a{/if}`). Легітимні однолітерні українські слова (`я`, `і`, `в`, `у`, `з`) і порожня гілка `{else}{/else}` — НЕ помилка. Викликати в `restore()` (raise ValueError «зайвий артикль/літера в гілці: …») і `line_errors()`. НЕ залежить від `gender_enabled` (перевіряти завжди, як `tags_nest`).
3. Unit-тести в `test_pipeline.py`:
   - хибні спрацювання `line_errors(source, uk, cfg, "narrator")` на реальних рядках 259, 715, 889 → НЕ порожні → тепер ПОРОЖНЬО (0 помилок);
   - справжні «ви» (id 1, 2, 29 з прогону v2: «Звісно, ви йшли тим самим шляхом…», «Що ви робили стільки тижнів?!…») → далі помилка;
   - `stray_branch`: реальний рядок id 3 `…{else}а{/else} вкритому…` → помилка/відмова `restore`; `{else}{/else}` → ок; `{if=x}я{else}він{/if}` → ок; `{if=x}a {/if}word` → ок (це не ціла гілка).
   Усі 73 тести + нові — OK.
4. Перевірки: `python -m py_compile pipeline.py test_pipeline.py`; `python -m unittest test_pipeline.py test_mamay_handoff.py`; `python pipeline.py validate` (GPU-free) — очікувано: 3 хибні «ви» зникнуть, натомість з'явиться 1 помилка зайвого артикля в рядку 7 `fall_end1.rpy`; підсумок ~8 помилок. Числа зафіксувати.
5. `LAB_LOG.md`: 1 короткий запис. Живі сервери 10107/10108 не чіпати; git commit/push не робити; `TASK_SPEC.md` не чіпати.

# TASK_SPEC — 2026-12-24 (живий прогін ctx 8192: Mamay перейшов на «ви» — правило + валідатор)

## Контекст (живий прогін 09:34–09:40, EXIT=0)
Mamay Q4_K_M `-c 8192 -ngl 50` переклав 30 рядків за 328 s (3 запити: 3403→2212 tok 202.6 s; 3257→946 tok 85.9 s; 2761→328 tok 29.1 s; 0 truncations; 10.9–11.2 t/s), restore Nemo у видимому вікні OK, validate errors 0. Але якість гірша: після правила «never slash → {ukg}» модель **10+ разів звертається до гравця як «ви/вам/вас/ваші»** («Ви просто йшли поруч…», «На мить ви уявили…», «Ви бачили його ще до її», «Ви не могли згадати…»), жодного `{ukg=…}` не з'явилося — вона оминає роди через множину «ви». Валідатор цього не ловить (слешів нема, `untagged_gender` бачить лише однину). Плюс дрібні граматичні ляпи («Це був наліпка», «вуличці», дубль «знову» в id 16). Усе GPU-free: правимо промпт і валідатор, потім архітектор перезапустить живий прогін.

## Кроки
1. `pipeline.py` `SYSTEM`: замінити рядок `- Address the player as «ти» (not «ви»), per the glossary.` на сильніше правило (можна кілька рядків):
   - `- The player character is always addressed as «ти» (second person singular, informal): never «ви», «вас», «вам», «ваші». Only a child speaking politely to an unfamiliar adult may use «ви» (see glossary).`
   - `- Never dodge gendered forms by switching to «ви» or plural; for the player use {ukg=masculine|feminine|neutral}.`
   `GENDER_SYSTEM` і решту правил не чіпати.
2. Новий helper `player_formal(text, source, speaker)` у `pipeline.py`: повертає знайдене «ви-слово» або `None`.
   - Спрацьовує лише коли `speaker` (casefold) == `"narrator"` (`restore`/`line_errors` без переданого `speaker` — не спрацьовує).
   - У `text` прибрати `{...}`-теги (як у `slash_gender`), шукати цілі слова (нижній регістр, українська межа слова): `ви`, `вас`, `вам`, `вами`, `ваш`, `ваша`, `ваше`, `ваші`, `вашої`, `вашій`, `вашого`, `вашому`, `вашим`, `вашими`, `вашому`, `ваше` тощо (регулярка на основу `ваш\w*` + окремі займенники).
   - Спрацьовує лише якщо в `source` є англійське `you` (`\byou(?:r|rs|rself|rselves)?\b`, casefold) і **немає** множинних маркерів: `you three`, `you two`, `you four`, `you both`, `both of you`, `you all`, `you guys`, `you kids`, `you children`, `yourselves`, `each of you`, `all of you`. (Тоді лінія на кшталт id 17 із `you three/yourselves` і «вас/ви троє» — не помилка.)
   - Повертає перше знайдене слово.
3. `restore(translated, source, tokens, cfg=None, speaker=None)`: якщо `gender_enabled(cfg)` і `speaker` передано — `player_formal` → `raise ValueError("звертання «%s» до гравця замість «ти»" % word)`. `line_errors(source, current, cfg=None, speaker=None)` додає відповідну помилку. Оновити виклики: `translate_batch` → `restore(..., cfg, it.speaker)`; перевірка кешу в `cmd_translate` → `line_errors(it.source, cached, cfg, it.speaker)`; `cmd_check_files` → `line_errors(it.source, it.current, cfg, it.speaker)`.
4. Unit-тести в `test_pipeline.py` на реальних рядках:
   - narrator + source «You were simply walking alongside them…» + «Ви просто йшли поруч із ними…» → помилка/відмова restore;
   - id 17 source з `you three`/`yourselves` + «…як {if=…}ви троє{else}вони{/if}… вас…» → НЕ помилка;
   - `speaker="tam"` + «ви» → НЕ помилка; `speaker=None` → НЕ помилка;
   - narrator + source без `you` + «ви» → НЕ помилка;
   - `restore(..., speaker="narrator")` відхиляє «На мить ви уявили…».
   Наявні 71 тест не ламати.
5. Перевірки: `python -m py_compile pipeline.py test_pipeline.py`; `python -m unittest test_pipeline.py test_mamay_handoff.py` — усі OK. `python pipeline.py validate` (GPU-free) тепер очікувано покаже нові помилки «ви» у поточних 30 рядках `fall_end1.rpy` (це підтвердження детектора; рядки не перекладати, файл не редагувати).
6. `LAB_LOG.md`: 1 короткий запис. Живі сервери 10107/10108 не чіпати; git commit/push не робити; `TASK_SPEC.md` не чіпати.

# TASK_SPEC — 2026-12-24 (фікс гонки stop_process_tree: уже завершений PID = успіх)

## Контекст (живий прогін 09:25)
Живий прогін `translate_with_mamay.py translate --only "Step 1/fall_ended/fall_end1.rpy" --force --limit 30` (ctx 8192) **не дійшов до перекладу**: `stop_original_server` спершу успішно вбив дерево Nemo (`taskkill PID 5896 /T /F` → SUCCESS для 9476, 23560, 9088, 5896), а потім повторно перевірив «surviving original-tree PID 5896» — процес уже мертвий, `taskkill` повернув exit 255 з текстом `There is no running instance of the task.`, а `ctypes` fallback `TerminateProcess` дав `OSError: [Errno 5]` (на вже завершеному процесі). Через це wrapper впав з RuntimeError, переклад не запустився (0 нових рядків), хоча restore Nemo відпрацював успішно (видиме вікно, health 200, статус loaded). Також це регресія: стара версія приймала `not found`/`не знайдено` як успіх, нова приймає лише returncode 0.

## Що виправити в `translate_with_mamay.py`
1. `stop_process_tree(pid)` (Windows): вважати завершений або неіснуючий процес **успіхом** (ідемпотентність):
   - перед спробами вбивства перевірити, чи процес ще живий (напр., `OpenProcess(SYNCHRONIZE|PROCESS_QUERY_LIMITED_INFORMATION)` + `WaitForSingleObject(handle, 0) == WAIT_OBJECT_0` або `GetExitCodeProcess != STILL_ACTIVE`; якщо `OpenProcess` повертає `ERROR_INVALID_PARAMETER (87)` — процес уже зник); якщо мертвий — залогувати `PID %s already exited` і повернутися успішно;
   - `taskkill` з ненульовим кодом вважати успіхом, якщо в його виводі є `no running instance`/`not found`/`не знайдено` (регістронезалежно), або якщо після нього процес уже не живий;
   - `ctypes` fallback: якщо `TerminateProcess` дав `OSError` (зокрема errno 5), але процес уже не живий (перевірити `process_alive(pid)`) — це успіх; якщо процес справді живий і зупинити не вдалося — і далі raise `RuntimeError` з деталями.
2. `stop_original_server(...)`: не падати на «surviving» PID зі знімка, що вже завершився (обгорнути/оновити перевірку: list після першого `stop_process_tree` не повинен містити мертвих PID; якщо PID зник між знімком і перевіркою — це не помилка). Не змінювати семантику «вбиваємо лише ідентифіковане дерево оригіналу».
3. GPU-free unit-тести в `test_mamay_handoff.py`:
   - `stop_process_tree`: taskkill rc=255 + `There is no running instance of the task.` → повертає успіх (без винятку); taskkill fail + ctypes TerminateProcess OSError(5), але process_alive==False → успіх; process_alive==True і термінація не вдалася → RuntimeError; process_alive==False до спроби → успіх без taskkill/ctypes;
   - `stop_original_server` зі знімком, де частина PID уже зникла, не кидає винятку і зупиняє решту;
   - наявні 66 тестів не ламати (можна мокати нові хелпери).
4. Перевірки: `python -m py_compile translate_with_mamay.py test_mamay_handoff.py`; `python -m unittest test_mamay_handoff.py test_pipeline.py` — усі OK.
5. `LAB_LOG.md`: 1 короткий запис із фактом живої помилки (09:25, PID 5896, retcode 255/errno 5). Живі сервери/launcher 10107/10108 не чіпати (Nemo зараз працює на 10107, health 200); git commit/push не робити; `TASK_SPEC.md` не чіпати.

# TASK_SPEC — 2026-12-24 (видиме вікно відновленого Nemo у restore_launcher)

## Мета
Після Mamay-handoff відновлений Nemo (`start_basalt_10107.bat`) має запускатися у **видимому вікні консолі з живим виводом** (щоб користувач бачив швидкості/логи basalt), а не з порожнім вікном із DEVNULL. Користувач прямо попросив: «в наступний раз запускай так щоб я бачив швидкості».

## Вимоги до зміни `translate_with_mamay.py` (`start_restore_launcher`)
1. На Windows: запускати launcher так, щоб basalt писав у **видиме** консольне вікно (не DEVNULL для stdout/stderr), але:
   - wrapper не має блокуватися на `pause` у кінці bat — stdin дочірнього cmd має бути NUL (напр. `< nul` або DEVNULL), щоб після зупинки сервера вікно закривалося саме;
   - wrapper не має успадковувати власні std-хендли в дочірній процес (щоб не ловити `OSError(22)`/0xC0000142 і не тримати пайп відкритим, коли wrapper завершується): зовнішній запуск через `cmd.exe /c start "" ...` або еквівалент із `DETACHED_PROCESS`/`CREATE_NEW_PROCESS_GROUP` + DEVNULL для самого launcher-процесу; вікно не мінімізоване (`/MIN` прибрати), cwd = тека launcher-а не обов'язково (bat сам робить `cd /d "%~dp0"`).
   - Порт/health/models-полінг (`restore_original`) і `wait_for_restored_model` лишити без змін; якщо можна — додати в лог рядок із фактичним способом запуску (видиме вікно).
   - На не-Windows — попередня поведінка.
2. GPU-free тести в `test_mamay_handoff.py`: перевірити, що на Windows `start_restore_launcher` викликає Popen із видимим запуском (без `CREATE_NO_WINDOW`/не DEVNULL для дочірнього basalt; stdin NUL) і повертається одразу; наявні тести не ламати. Не запускати справжній basalt/launcher на 10107 під час unit-тестів (можна підмінювати Popen/launcher фейковим .bat, як у наявних тестах).
3. Перевірки: `python -m py_compile translate_with_mamay.py test_mamay_handoff.py`; `python -m unittest test_mamay_handoff.py test_pipeline.py` — усі OK.
4. `LAB_LOG.md`: 1 короткий запис. Живі сервери/launcher на 10107/10108 не запускати/не зупиняти; git commit/push не робити; `TASK_SPEC.md` не чіпати.

# TASK_SPEC — 2026-12-24 (Mamay Q4: context 8192, критичні фікси валідатора/промпта/wrapper)

## Контекст
Пробний прогін Mamay Q4_K_M (30 рядків) виявив: (1) модель пише родові форми через слеш («йшов/йшла», «уявив/уявила», «приїхав/приїхала») замість `{ukg=...}`, і валідатор це пропускає; (2) у гілках `{if=...}...{else}...{/if}` з'являються залишкові артиклі («{else}а{/else}»), що ламає фразу; (3) wrapper не зміг прибрати Mamay, коли taskkill впав (0xC0000142), і відновив Nemo у зайняту VRAM (Nemo піднявся в статусі loading і впав). Рішення: лишаємось на Mamay Q4_K_M, context=8192. Живі прогони Mamay НЕ виконувати (це зробить архітектор окремо, бо handoff зупиняє Nemo — backend самого @coder). Усі зміни GPU-free.

## Кроки
1. `pipeline.py` `SYSTEM`: додати правила (в стилі наявних):
   - Never write masculine/feminine alternatives with a slash like "йшов/йшла"; for the player use {ukg=masculine|feminine|neutral}.
   - Address the player as «ти» (not «ви»), per the glossary.
   - For "conditions": every branch combination must read as a grammatical Ukrainian sentence. If a branch is an English article (a/an/the) or has no natural Ukrainian equivalent, leave that branch empty or restructure the sentence; never leave a stray single letter like "а" in a branch.
   НЕ змінювати `GENDER_SYSTEM`, `CACHE_FORMAT`, `restore`-контракт крім п.2.
2. `pipeline.py`: новий helper `slash_gender(text) -> str | None` — шукає токени зі слешем (напр. `йшов/йшла`, `уявив/уявила`, `приїхав/приїхала`, `рад/рада`): токен ділиться на 2 частини, обидві — українські літери; спрацьовує, якщо токен стоїть у межах 3 слів після «ти» АБО будь-яка частина матчить `GENDER_WORD`/`GENDER_WORDS` (щоб не ловити «так/ні», «він/вона» поза контекстом гравця). Викликати:
   - у `restore()` (коли `gender_enabled(cfg)`): якщо знайдено — `raise ValueError("родова форма через слеш «%s» замість {ukg=...}")`;
   - у `line_errors()`: додати відповідну помилку для готових рядків.
   Додати unit-тести на реальних рядках: «Ти просто йшов/йшла поруч із ними.» → помилка; «На мить ти уявив/уявила… коли ти вперше сюди приїхав/приїхала…» → помилка; «Так/ні» і «він/вона» без «ти» поруч → не помилка; `restore` відхиляє такий переклад.
3. `translate_with_mamay.py` (надійність cleanup/restore):
   - `stop_process_tree(pid)`: якщо `taskkill` повернув ненульовий код (зокрема 0xC0000142/3221225794) або впав — fallback: на Windows завершити процес через `ctypes` (`OpenProcess(PROCESS_TERMINATE)` + `TerminateProcess`, закрити handle), на інших — `os.kill(pid, SIGKILL)`; якщо і це не вдалося — raise з деталями. Не вважати 0xC0000142 успіхом.
   - `listening_pids(port)`: якщо `netstat` впав/порожній — fallback через PowerShell `Get-NetTCPConnection -State Listen -LocalPort <port>` (явні DEVNULL stdio, timeout); якщо і це не вдалося — raise.
   - `restore_original()`: ПЕРЕД запуском launcher'а переконатися, що порт `original.port` вільний (`wait_for_port_free` з коротким таймаутом; якщо зайнятий — raise, не запускати launcher); ПІСЛЯ `wait_for_server` дочекатися, що у `/v1/models` модель має статус готовності (якщо є поле `status.value` — не `loading`/`starting`, напр. `loaded`/`ready`/`idle` або поле відсутнє), полінг до `startup_timeout`, інакше raise «restored server is still loading».
   - GPU-free тести: taskkill fail → ctypes/os.kill fallback викликано; netstat fail → PowerShell fallback; restore не запускає launcher при зайнятому порту; restore чекає status loading→loaded і падає на вічному loading.
4. `config.json` (локальний, gitignored): `mamay.context` = 8192; `mamay.gpu_layers` = 50 (якщо при живому тесті не влізе — архітектор зменшить); `mamay.min_tokens_per_second` = 5.0; `batch_size` = 20; `mamay.gguf` лишити Q4_K_M; `llm` не чіпати.
5. Перевірки: `python -m py_compile pipeline.py translate_with_mamay.py test_pipeline.py test_mamay_handoff.py`; `python -m unittest -v test_pipeline.py test_mamay_handoff.py` — всі OK. Додатково `python pipeline.py validate` (GPU-free, lint): очікується, що він ТЕПЕР покаже помилки слеш-форм у поточних 30 рядках `fall_end1.rpy` (це підтвердження детектора; самі рядки не перекладати).
6. LAB_LOG.md: 1 короткий запис. Не робити git commit/push; TASK_SPEC.md не чіпати; живі LLM/Mamay/Nemo-перезапуски не запускати.

# TASK_SPEC — 2026-12-24 (варіант B: Mamay Gemma-3-27B Q4_K_M, перші 30 рядків Step 1)

## Мета
Виконати пробний переклад перших 30 рядків Step 1 через MamayLM-Gemma-3-27B-IT-v2.0-Q4_K_M на GPU, заміряти швидкість і показати якість. Nemo після тесту має лишитися відновленим на 10107.

## Підготовка (обов'язково до запуску)
1. Зробити бекап (не перезаписувати): `cache/backups/mamay_q4_30/` — копії `config.json`, `workspace/game/tl/ukrainian/Step 1/fall_ended/fall_end1.rpy`, `cache/translations.jsonl`.
2. У `config.json` (локальний) змінити ЛИШЕ `mamay` і `batch_size`:
   - `mamay.gguf`: `"C:/local_models/mamay/MamayLM-Gemma-3-27B-IT-v2.0-Q4_K_M.gguf"`
   - `mamay.context`: 4096
   - `mamay.gpu_layers`: почати з 999; якщо llama.cpp не влазить (fit-попередження) — зменшити до часткового офлоаду (напр. 50, потім 40) і повторити
   - `mamay.min_tokens_per_second`: 0.5 (щоб guardrail не блокував експеримент; фактичний t/s все одно заміряти)
   - `mamay.startup_timeout`: 600; `mamay.request_timeout`: 1800; `mamay.pipeline_timeout`: 3600
   - `batch_size`: 20 (щоб бачити 2 батчі: 20/30 і 30/30)
   - `llm` НЕ змінювати. Перед запуском зафіксувати `nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader`.
3. Переконатися, що зараз Nemo на 10107 слухає (інакше підняти `C:\basalt090\start_basalt_10107.bat`).
4. Запустити: `python translate_with_mamay.py translate --only "Step 1/fall_ended/fall_end1.rpy" --force --limit 30` (system Python, cwd D:\llm\renpy_translate). Це: VRAM preflight → зупинка Nemo → старт Mamay Q4_K_M → health/models/smoke → pipeline translate 30 рядків → зупинка Mamay → restore Nemo через launcher → verify /v1/models.
   - Якщо буде fit-попередження (`failed to fit params`) або guardrail швидкості — подивитися `logs/mamay_handoff.log` і `logs/mamay_server.log`, зменшити `mamay.gpu_layers` (50 → 40) і повторити (максимум 3 спроби разом). Якщо і після 40 t/s < 1.0 або smoke падає — зупинитися, відновити Nemo (launcher `start_basalt_10107.bat` від'єднано + перевірити `/v1/models`) і чесно доповісти.
5. Після прогону обов'язково перевірити відновлення: `http://127.0.0.1:10107/health` + `/v1/models`; при необхідності відновити Nemo вручну launcher-ом. Порт 10108 має бути вільний. Якщо restore у wrapper впав — описати причину; не залишати Mamay живим.
6. Заміряти швидкість: загальний час wrapper/translate (exit code, тривалість), час старту Mamay і smoke, час кожного батчу з stdout pipeline (`20/30`, `30/30`), t/s із `logs/mamay_server.log` (рядки `eval time = ... tokens per second` і `prompt eval time`) за цей запуск (offset), VRAM під час роботи Mamay (nvidia-smi), фактичне `gpu_layers`, чи був CPU-fallback.
7. Показати результат: усі 30 пар «EN → UK» (довгі обрізати до ~140 символів, повні пари зберегти у `logs/mamay_q4_30lines.txt`), перевірити збереження плейсхолдерів/тегів і наявність грубих помилок (кальки, обірвані фрази). Виконати `python pipeline.py validate` (exit 0, errors 0) і `python pipeline.py scan --only "Step 1/*"`.
8. LAB_LOG.md: 1 короткий запис з фактичними числами. Код НЕ змінювати (якщо не знадобиться дрібний фікс `translate_with_mamay.py` для KV-прапорців — тоді мінімально, з тестом). Не робити git commit/push. TASK_SPEC.md не чіпати.

Звіт українською: швидкість (t/s, час батчів, старт/smoke), якість (30 пар або вибірка + шлях до повного файлу), стан Nemo після restore, висновок «Mamay Q4_K_M vs Nemo» щодо якості й швидкості.

# TASK_SPEC — 2026-12-24 (Step 1: чанк 2 — --limit 600, batch 40)

## Мета
Продовжити накопичення перекладу Step 1 одним довгим запуском (15 батчів по 40).

## Кроки
1. Перевірити Nemo на 10107 (/health + /v1/models; якщо ні — підняти launcher від'єднано з DEVNULL). `config.json`: `batch_size=40`, `llm`/`mamay` не чіпати.
2. `python pipeline.py translate --only "Step 1/*" --limit 600` (без `--force`, system Python, cwd D:\llm\renpy_translate). Зафіксувати exit code, загальний час, кількість `НЕ ПЕРЕКЛАДЕНО` і retry-помилок; по можливості додати таймінги першого і останнього батчу та кількість оброблених файлів (які файли Step 1 вже мають переклад).
3. `python pipeline.py validate` (exit 0, errors 0) і `python pipeline.py scan --only "Step 1/*"`. Показати 5 нових пар (скорочено) і будь-які видимі грубі дефекти (обірвані фрази, поламані теги).
4. LAB_LOG.md: 1 короткий запис (час, failures, errors, прогрес X/21490, файли). Не робити git commit/push; Nemo не зупиняти; Mamay/build/force/GUI не запускати; код не змінювати; тимчасові файли прибрати.

# TASK_SPEC — 2026-12-24 (Step 1: чанк 1 — --limit 200, batch 40)

## Мета
Почати накопичувати переклад Step 1 і перевірити, чи «повільний перший батч» повторюється в новому процесі та як тримається темп на 5 батчах по 40.

## Кроки
1. `config.json`: лишити `batch_size=40` (якщо не 40 — виставити 40; `llm`/`mamay` не чіпати). Nemo має слухати 10107 (якщо ні — підняти launcher від'єднано з DEVNULL і чекати /health+/v1/models до 300 с).
2. Живий прогін: `python pipeline.py translate --only "Step 1/*" --limit 200` (без `--force`, system Python, cwd D:\llm\renpy_translate). Записати exit code, загальний час і час КОЖНОГО з 5 батчів (рядки прогресу `40/200` … `200/200`; міряти часові мітки до/після кожного рядка прогресу або з таймінгу stdout). Зафіксувати кількість `НЕ ПЕРЕКЛАДЕНО` і retry-помилок.
3. Показати 6–8 нових пар «оригінал → переклад» (скорочено), оцінити якість: кальки, обірвані фрази, узгодження роду, `{ukg=...}` там, де про гравця.
4. `python pipeline.py validate` (exit 0, errors 0) і `python pipeline.py scan --only "Step 1/*"` (скільки перекладено з 21490).
5. LAB_LOG.md: 1 короткий запис (час кожного батчу, failures, errors, прогрес). Не робити git commit/push; Nemo не зупиняти; Mamay/build/force/GUI не запускати; код не змінювати; тимчасові helper-файли прибрати.

# TASK_SPEC — 2026-12-24 (пробний batch_size=40, --limit 80 на Nemo)

## Мета
Перевірити, чи великий батч дає приріст швидкості й стабільність (JSON/валідація), перед запуском Step 1 чанками.

## Кроки
1. У локальному `config.json` (gitignored) змінити лише `batch_size`: 20 → 40. `llm` і `mamay` не чіпати. Cache fingerprint від batch_size не залежить, старі 60 рядків мають лишитися.
2. Переконатися, що Nemo слухає 10107 (якщо ні — підняти `C:\basalt090\start_basalt_10107.bat` від'єднано з DEVNULL, як раніше, чекати /health + /v1/models до 300 с).
3. Виконати `python pipeline.py translate --only "Step 1/*" --limit 80` (без `--force`, system Python, cwd D:\llm\renpy_translate). Зафіксувати exit code, загальний час, час кожного батчу з рядків прогресу (`min(i+size,...)/80`), кількість `НЕ ПЕРЕКЛАДЕНО` і будь-які retry-помилки в stdout. Якщо батч 40 часто падає у split/retry — зафіксувати це (це головний критерій: прийнятний batch чи ні).
4. Показати 8–10 нових пар «оригінал → переклад» (скорочено довгі) — звернути увагу на природність, кальки, обірвані фрази (`Цю почісав місце…`).
5. Виконати `python pipeline.py validate` (exit 0, errors 0) і `python pipeline.py scan --only "Step 1/*"` (скільки перекладено).
6. LAB_LOG.md: 1 короткий запис (batch, час/батч, failures, errors). Не робити git commit/push; Nemo не зупиняти; Mamay/build/force/GUI не запускати; код не змінювати.

# TASK_SPEC — 2026-12-24 (якість промпта/глосарія + замір швидкості batch_size=20)

## Контекст
Живий прогін 20 рядків: 264.6 s (~13.2 s/рядок), 0 failures, validate OK. Швидкість означає ~79 год на 21490 рядків Step 1, тому треба (а) трохи підняти batch, (б) підчистити якість. У видимому прикладі: «не рідко» замість «нерідко», «Цю теж був із велосипедом» (калька/неузгодження), «Ейкорн-Роуд» без глосарію.

## Кроки
1. `glossary.json`: у `terms` додати `"Acorn Road": "Ейкорн-Роуд"` (якщо ще немає) та, якщо трапляються в наявних 20 перекладах інші послідовно вживані власні назви/вулиці — лише беззаперечні (не вигадувати). JSON має лишитися валідним; інші правила не змінювати.
2. `pipeline.py` `SYSTEM`: додати 3 короткі правила українською/англійською в стилі наявних рядків (не переписувати решту):
   - писати природною українською: без кальок з англійської, без англійського порядку слів; «was with his bike» → «приїхав зі своїм велосипедом», а не «був із велосипедом»;
   - дотримуватися українського правопису прислівників (нерідко, поступово, щодня) і узгодження роду/числа;
   - власні назви транслітерувати послідовно за Glossary.
   НЕ змінювати `GENDER_SYSTEM`, `restore`, `line_errors`, `CACHE_FORMAT` (fingerprint сам врахує зміну system/glossary).
3. Перевірити unit-тести: `python -m unittest test_pipeline.py test_mamay_handoff.py` — усі OK (якщо тест порівнює точний SYSTEM, оновити очікування в тесті).
4. У локальному `config.json` (gitignored) змінити лише `batch_size`: 10 → 20. `llm` і `mamay` не чіпати.
5. Живий прогін (Nemo на 10107 вже слухає; якщо ні — підняти launcher від'єднано, як у попередньому ТЗ): `python pipeline.py translate --only "Step 1/*" --limit 40` (без `--force`). Зафіксувати exit code, загальний час, час на батч (з рядків прогресу), кількість `НЕ ПЕРЕКЛАДЕНО`, кількість `{ukg=...}` у нових 40 рядках.
6. Показати ~10 нових пар «оригінал → переклад» і оцінити, чи зникли зауваження з контексту (нерідко, «був із велосипедом», Ейкорн-Роуд). Виконати `python pipeline.py validate` (exit 0, помилок 0) і `python pipeline.py scan --only "Step 1/*"`.
7. LAB_LOG.md: 1 короткий запис (що змінено, час/батч, failures, errors, приклади). Не робити git commit/push; не зупиняти Nemo; не запускати Mamay/build/force/GUI.

# TASK_SPEC — 2026-12-24 (живий короткий прогін translate --limit 20 на Nemo)

## Мета
Оцінити живий переклад через основний Nemo-backend: підняти сервер на 10107, перекласти перші 20 рядків `Step 1/*` без `--force` (кеш зараз 0 байт), перевірити якість і відхилення валідатора. Mamay не запускати.

## Кроки
1. Перевірити, чи слухає 10107 (`http://127.0.0.1:10107/v1/models`). Якщо ні — запустити `C:\basalt090\start_basalt_10107.bat` від'єднано/згорнуто з `DEVNULL` stdio (напр. `cmd.exe /c ...` через Popen з `stdin/stdout/stderr=DEVNULL`, `CREATE_NEW_CONSOLE`, мінімізовано, як `start_restore_launcher`), НЕ блокуватися на його `pause`. Чекати до 300 с `/health` і непорожній `/v1/models`; зафіксувати id моделі та `nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader`.
2. Виконати `python pipeline.py translate --only "Step 1/*" --limit 20` (system Python, cwd D:\llm\renpy_translate; БЕЗ `--force`). Зафіксувати exit code, тривалість, рядки прогресу, кількість `НЕ ПЕРЕКЛАДЕНО`.
3. Показати з фактичного `workspace/game/tl/ukrainian/Step 1/...` (або з `cache/translations.jsonl`): перші ~10 пар «оригінал → український переклад», чи збережені `[[TAG_n]]`/`[[VAR_n]]`→`{...}`/`[...]`, чи є `{ukg=...}` де доречно, чи немає росіянізмів/кальок у видимому прикладі.
4. Виконати `python pipeline.py validate` (lint; очікування: помилок 0; якщо з'являться нові помилки в перекладених рядках — навести точні рядки). Виконати `python pipeline.py scan` для підсумку «рядків / перекладено».
5. НЕ запускати `build`, `translate` без `--limit`, `--force`, Mamay-handoff, `translate_with_mamay.py`. Nemo-сервер ПІСЛЯ прогону не зупиняти (лишити як було). Не робити git commit/push; не змінювати код, якщо не виникне явного бага (тоді — мінімальний фікс + тест і описати в звіті).
6. LAB_LOG.md: 1 короткий запис у кінці з фактичними числами (модель, час, exit code, failures, errors, перекладено).

Звіт українською: фактичні exit codes/час, приклади перекладів, failures/помилки lint, `git status --short`.

# TASK_SPEC — 2026-12-24 (GPU-free validate/lint/build + чиста тестова копія гри)

## Мета
Перевірити Етап 5–6 (fonts/init_lang/uk_gender + Ren'Py SDK lint + build) на реальних даних і підготувати чисту тестову копію гри для фінального візуального тесту. LLM/GPU не запускати, повний переклад не робити. Оригінальну Steam-гру (`C:/Program Files (x86)/Steam/steamapps/common/Our Life Now & Forever`) НЕ змінювати.

## Кроки
1. Створити чисту копію гри (без tl/ukrainian) у `D:/llm/renpy_test_game` (якщо теки вже немає — `robocopy "C:\Program Files (x86)\Steam\steamapps\common\Our Life Now & Forever" "D:\llm\renpy_test_game" /E /NFL /NDL /NJH /NJS /NP` або Copy-Item -Recurse; 2245 файлів, ~1.43 GiB). Переконатися, що `D:/llm/renpy_test_game/game/archive.rpa` існує, а `D:/llm/renpy_test_game/game/tl/ukrainian` НЕ існує (якщо існує — видалити перед тестом). Копія мусить бути ПОЗА репозиторієм.
2. У локальному `config.json` (gitignored) встановити `"test_game_dir": "D:/llm/renpy_test_game"`. Решту полів, зокрема `llm` і `mamay`, не змінювати.
3. Виконати `python pipeline.py validate` (system Python, cwd = D:\llm\renpy_translate). Це `write_extras` + `check_files` + Ren'Py SDK `lint`; очікування: `validate: помилок 0, неперекладених рядків 48940` (або фактичне число), exit 0. Зберегти фактичний вивід. `build/lint.txt` переглянути на рядки з `tl/ukrainian` або `Traceback`.
   - Якщо lint впав через згенеровані нами `fonts.rpy` / `uk_gender.rpy` / `init_lang.rpy` — виправити МІНІМАЛЬНО в `pipeline.py` (`write_extras`/`gender_rpy`) і повторити `validate`; додати/оновити unit-тест за потреби.
   - Якщо проблеми в файлах самої гри (не `tl/ukrainian`) — НЕ виправляти гру, лише зафіксувати точні рядки lint у звіті.
4. Виконати `python pipeline.py build --allow-partial` (без `--force`). Очікування: `build: ...build\ukrainian_patch.zip`, exit 0. Перевірити zip-архів: усі записи починаються з `game/tl/ukrainian/`; присутні `fonts.rpy`, `init_lang.rpy`, `uk_gender.rpy`, `fonts/Montserrat-Regular.ttf`, `fonts/Montserrat-Bold.ttf`, `fonts/Montserrat-Italic.ttf`, `fonts/Montserrat-BoldItalic.ttf`, `fonts/OFL.txt`; немає `.rpyc`, `.tmp`, `.bak`, `config.json`; кількість `.rpy` файлів відповідає `workspace/game/tl/ukrainian`. Навести фактичний список/зведення.
5. Перевірити, що build скопіював патч у тестову копію: `D:/llm/renpy_test_game/game/tl/ukrainian/` містить ті самі файли (включно з `fonts/`), а `D:/llm/renpy_test_game/game/tl/ukrainian/fonts/OFL.txt` існує.
6. Лінт тестової копії (не обов'язково, якщо п.3 вже чистий): `& <sdk>\lib\py3-windows-x86_64\python.exe <sdk_dir>\renpy.py D:/llm/renpy_test_game lint`; зафіксувати exit code і рядки з `tl/ukrainian` (якщо є). Не запускати GUI-гру.
7. LAB_LOG.md: 1 короткий запис у кінці (що зроблено, фактичні числа: errors/empty, кількість записів zip, exit codes). Якщо `pipeline.py`/`test_pipeline.py` змінювалися — запустити `python -m py_compile pipeline.py test_pipeline.py` і `python -m unittest test_pipeline.py test_mamay_handoff.py`.
8. Не робити git commit/push. Не запускати LLM/GPU, не запускати `translate`, не чіпати оригінальну Steam-гру.

Звіт: фактичні результати кожного кроку (exit code, вивід validate/build, склад zip, стан тестової копії, `git status --short`).

# TASK_SPEC — 2026-12-24 (аудит після push 6864f95)

## Вузьке ТЗ: дрібні дефекти надійності pipeline + документація

Контекст: аудит виявив реальні дефекти в pipeline.py, застарілий gen_templates.py з хардкодом D:/ шляхів і відсутність опису translate_with_mamay.py у README. Живі LLM/GPU/Ren'Py запуски НЕ виконувати. config.json і оriginal .rpy/.rpa не чіпати.

1. pipeline.py `cmd_translate`: `--limit 0` зараз перетворюється на безліміт (`args.limit if args.limit else inf`). Зробити `budget = float(args.limit) if args.limit is not None else float("inf")`; якщо `args.limit is not None and args.limit < 0` — `die("--limit має бути >= 0")`. Додати тест: `cmd_translate` з limit=0 на тимчасовому tl-файлі з 1 рядком не викликає ask_llm і не змінює файл.
2. pipeline.py `load_cache`: читати файл як байти, кожен рядок декодувати окремо з `errors`-перевіркою; пропускати рядки, що не декодуються UTF-8, не є JSON-об'єктом (напр. `null`, `[]`, `123`) або не мають рядкових fp/key/uk. Не падати на битому кеші. Додати тест: файл із [невалідний UTF-8 байт у рядку, `null`, валідний запис] → повертається лише валідний запис.
3. pipeline.py `write_atomic`: фіксований `<file>.tmp` замінити на унікальний у тій самій теці (напр. `"%s.%d.%d.tmp" % (path.name, os.getpid(), time.time_ns())`); після вичерпання 5 спроб PermissionError — best-effort `os.unlink(tmp)` і raise. Наявний `test_write_atomic_retries_permission_error` має далі проходити (можна доповнити перевіркою, що ім'я tmp унікальне/без залишків).
4. pipeline.py `parse`: заголовок `translate ukrainian style default:` не розпізнається поточним regex `translate\s+%s\s+(\w+)\s*:`, тому block лишається попереднім. Змінити на `r"^\s*translate\s+%s\s+(\w+)(?:\s+[^:]*)?:" % LANG` (тоді block=`style` і наявний фільтр `block in ("python", "style")` його ігнорує). Додати regression-тест: діалоговий блок, далі style-блок із `font "x.ttf"`, далі strings-блок → parse не створює зайвих Item із style-блоку і не губить strings.
5. pipeline.py `check_files`: рядок, який залишився ідентичним оригіналу і є `translatable(it.source)` (напр. модель повернула англійське "Okay"), зараз не вважається ні порожнім, ні помилкою → проходить у збірку без `--allow-partial`. Рахувати його в `empty` поряд із `current == ""` ( `line_errors` не змінювати). Додати тест.
6. Видалити `gen_templates.py` (застарілий генератор із хардкодом `D:/llm/renpy_translate/...`, конфліктує з офіційним `pipeline.py templates`). Перевірити, що на нього ніде немає посилань у коді/README.
7. README.md: додати короткий розділ про `translate_with_mamay.py` — призначення, типовий запуск `& $py translate_with_mamay.py translate --only "Step 1/*" --limit 200`, ключі `mamay` у config, guardrails (VRAM preflight, fit/speed перевірки, min_tokens_per_second), temp config і автоматичний restore, логи `logs/mamay_handoff.log` та `logs/mamay_server.log`. Прибрати згадку про gen_templates.py, якщо є.
8. LAB_LOG.md: додати 1 короткий запис у кінці (що змінено, які команди/тести пройшли фактично).

Перевірка (обов'язково, system Python):
- `python -m py_compile pipeline.py test_pipeline.py test_mamay_handoff.py`
- `python -m unittest -v test_pipeline.py` і `python -m unittest -v test_mamay_handoff.py` — всі тести OK
- `git status --short` — показати; НЕ робити git commit/push і не запускати живі LLM/Ren'Py/GPU.

# TASK_SPEC — 2026-12-23 (Git commit cleanup)

## Вузьке ТЗ: усунути warnings першого коміту

Після GitHub publication коміту git show --check повернув три warnings: TASK_SPEC.md:134 new blank line at EOF, assets/fonts/OFL.txt:21 trailing whitespace, pipeline.py:207 trailing whitespace. Для @coder:
1. Видалити лише ці whitespace-помилки, не змінюючи змісту або логіки. У pipeline.py прибрати пробіл після depth += c in "([" ; у OFL.txt прибрати trailing space у рядку про fonts; у TASK_SPEC.md прибрати зайву порожню лінію в кінці файлу.
2. Додати ці три файли до індексу та виконати git commit --amend --no-edit, зберігаючи повідомлення Initial commit і автора andrik77782.
3. Перевірити git status --porcelain=v1 (має бути порожнім) і git show --check --format= HEAD (exit 0, без warnings). Не робити push, remote, unit tests або живі LLM-запуски.

# TASK_SPEC — 2026-12-23 (GitHub publication)

## Вузьке ТЗ: підготовка першого коміту для GitHub

Контекс: D:\llm\renpy_translate не є Git-репозиторієм. Потрібно підготувати проєкт до публікації, ігноруючи ігрові файли, бекапи й локальні дані, та зробити перший коміт від акаунта andrik77782.

Для @coder:
1. Не змінювати логіку pipeline.py, translate_with_mamay.py, генераторів, тестів і оригінальні .rpy/.rpa. Не запускати живі LLM-сервери й повний переклад.
2. Додати кореневий .gitignore. Обов'язково ігнорувати: /workspace/, /cache/, /build/, /logs/, /game/, /tools/, /vars.txt, __pycache__/, *.py[cod], .venv/, venv/, .env* (крім .env.example), /config.local.json, /.mamay-config-*.json, **/backups/, *.bak, *~, *.zip, *.rpa, *.rpy, *.rpyc, *.rpyb. assets/fonts/ має залишатися в репозиторії разом із ліцензією OFL.
3. Для публічної збірки додати /config.json до .gitignore і створити валідний config.example.json на основі поточного config.json, але без локальних абсолютних шляхів до Steam, SDK, GGUF, llama-server, launcher і моделі. Залишити структура config і налаштування LLM/Mamay без змін; у example використати зрозумілі relative/placeholder шляхи. Оновити README.md: перед першим запуском скопіювати config.example.json у config.json і відредагувати локальні шляхи.
4. Виконати git init у D:\llm\renpy_translate. Налаштувати лише для цього репозиторію user.name=andrik77782 і user.email=andrik77782@users.noreply.github.com. Не змінювати global Git-конфігурацію.
5. git add .; перевірити git diff --cached --check і git ls-files. У індексі мають бути код, тести, документація, glossary.json, config.example.json, assets/fonts і .gitignore; у індексі не мають бути workspace/, cache/, logs/, build/, game/, tools/, vars.txt, бекапи, .env, config.json, zip/rpa/rpy/rpyc та __pycache__.
6. Створити перший коміт із повідомленням "Initial commit". Не робити push і не додавати remote без запиту користувача.
7. Після коміту повернути фактичні git status --short, git log -1 --format=fuller, git ls-files та список проігнорованих шляхів. Не змінювати TASK_SPEC.md.

# TASK_SPEC — 2026-12-23 (після живого прогону Mamay 06:36–10:01)

Контекст живого прогону (факти з logs/mamay_handoff.log, logs/mamay_server.log, exit 0, Nemo відновлено):
- pipeline обробив 200 рядків у Step 1/fall_ended/fall_end1.rpy; нових заповнених діалогів +98; 1 рядок відхилено валідатором (втрачено/продубльовано [[VAR_0]]);
- швидкість Mamay tg = 1.19 t/s, бо llama.cpp при старті написав:
  "W operator (): failed to fit params to free device memory: n_gpu_layers already set by user to 999, abort"
  (Q8_0 GGUF 26.74 GiB на 16 GiB RTX 5070 Ti, context 32768);
- попередня спроба 02:02–04:03 впала: "pipeline exited with code 120 | Mamay cleanup: [Errno 22] Invalid argument | restore: [Errno 22] Invalid argument", Nemo тоді лишився невідновленим.

Усі три експерименти нижче — GPU-free: НЕ запускати llama-server, Nemo, Mamay і pipeline з реальною LLM. Лише код + unit tests.

## Експеримент 1 (пункт 4): guardrail проти CPU-fallback Mamay
Мета: падати одразу з ясною помилкою, якщо Mamay не влазить у VRAM, замість того щоб палити години на 1.19 t/s.

translate_with_mamay.py:
1. start_mamay(): перед Popen запам'ятати поточний розмір logs/mamay_server.log (offset) і повертати (process, offset). Новий helper read_server_log(offset) читає лише байти, дописані цим запуском.
2. Нова функція mamay_fit_problem(text) -> str | None: повертає рядок-докази, якщо в тексті є (без урахування регістру):
   - "failed to fit params" (реальний рядок вище — вставити його в тест дослівно);
   - або рядок, що містить одночасно "n_gpu_layers already set by user" і "abort".
3. Нова функція last_eval_tokens_per_second(text) -> float | None: бере ОСТАННЄ входження у тексті або "eval time = ... (X tokens per second)" (реальний формат: "eval time =  592927.91 ms /   708 tokens (  838.65 ms per token,     1.19 tokens per second)"), або "tg = X t/s" (формат: "n_gen = 100, tg = 1.16 t/s, tg_3s = 1.18 t/s"). Якщо нічого немає — None.
4. run_handoff(): після wait_for_server і ДО запуску pipeline:
   - прочитати новий шматок логу; якщо mamay_fit_problem(chunk) — raise RuntimeError з цитатою рядка і підказкою (mamay.gpu_layers / mamay.context / менший квант GGUF). Наявний finally має прибрати Mamay і відновити Nemo.
   - після smoke_chat перевірити швидкість: tps = last_eval_tokens_per_second(chunk); якщо tps is not None і tps < float(mamay.get("min_tokens_per_second", 5.0)) — raise RuntimeError з фактичним tps і порогом (модель, схоже, на CPU). Якщо tps is None — лише log() попередження, не падати.
   - у жодному разі не запускати pipeline, якщо спрацював guardrail.
5. config.json → mamay: додати "min_tokens_per_second": 5.0 (решта — без змін; llm не чіпати).
6. test_mamay_handoff.py: нові GPU-free тести:
   - mamay_fit_problem(реальний рядок "failed to fit params...") правдивий; на здоровому лозі — None;
   - last_eval_tokens_per_second на реальному рядку "1.19 tokens per second" ≈ 1.19; на "tg = 28.5 t/s" ≈ 28.5; на порожньому тексті — None;
   - run_handoff із замоканими stop_original_server/start_mamay/wait_for_server/smoke_chat/stop_mamay/restore_original і шматком логу з fit-попередженням: повертає ненульовий код, pipeline Popen НЕ викликався, restore_original викликався;
   - існуючі 7 тестів test_mamay_handoff.py і test_pipeline.py мають далі проходити.
Перевірка: python -m py_compile translate_with_mamay.py pipeline.py test_mamay_handoff.py; python -m unittest -v test_mamay_handoff.py; python -m unittest -v test_pipeline.py (Python SDK: D:\renpy-sdk\x\renpy-8.6.2-sdk\lib\py3-windows-x86_64\python.exe).

## Експеримент 2 (борг): втрачений [[VAR_0]] у рядку [qiu.nickname]
Факт: рядок "Well, either way, that meant every one of you would be going to the dance hall. [qiu.nickname]'s parents had already promised to drive you. You couldn't miss it." (блок fall_end1_2cab9ea0) лишився "" через "втрачено або продубльовано [[VAR_0]]" після всіх retries.
Мета: мінімальний фікс + diagnosability, без зміни логіки для решти рядків.
pipeline.py:
1. restore(translated, source, tokens): якщо плейсхолдер зник/продубльований, але original — це VAR (t[0] == "[" і не "[["), спробувати «демаскування»: замінити в translated входження літерала original (напр. "[qiu.nickname]") на placeholder ph; далі звичайна перевірка. Якщо після цього всі умови виконані — прийняти. Це має бути обмежено лише VAR і лише коли count(original) == 1. Ризик невідомого тексту не збільшувати.
2. У повідомлення про невдачу (failures / translate_batch) додати сирий текст від моделі, обрізаний до ~160 символів (щоб наступний прогін показав, що саме повернула LLM). Не логувати весь батч.
3. test_pipeline.py: regression-тест на реальний рядок (protect → підставлений переклад із [qiu.nickname] замість [[VAR_0]] → restore приймає і повертає [qiu.nickname]); тест, що справжня втрата (без плейсхолдера взагалі) далі відхиляється; тест, що дубль [[VAR_0]] відхиляється.

## Експеримент 3 (борг): [Errno 22] Invalid argument у cleanup/restore
Факт: 04:03 pipeline вийшов з кодом 120 (CPython: помилка flush stdout при виході) і далі netstat/restore впали з [Errno 22] (Windows ERROR_INVALID_PARAMETER = 87 → errno 22). Найімовірніша причина: wrapper успадкував недійсні std-хендли (батьківська консоль/пайп закрився), а кожен subprocess.run/Popen без явного stdio передає їх далі.
Мета: wrapper не залежить від успадкованих std-хендлів.
translate_with_mamay.py:
1. Новий helper (напр. child_stdio_log()) -> відкритий файл logs/mamay_handoff.log в append; усі дочірні процеси (netstat, powershell, taskkill, nvidia-smi, pipeline Popen, llama-server Popen) отримують явні stdout/stderr (файл або DEVNULL) і stdin=DEVNULL, close_fds=True — ніколи не успадковують stdout/stderr wrapper.
2. log(): print() захистити try/except Exception (падіння print не має валити cleanup); у main() перед виходом — захищений flush/закриття (щоб не отримувати exit 120).
3. stop_mamay()/restore_original(): помилка netstat/powershell не має маскувати головну причину — збирати всі помилки в errors і логувати traceback (вже є), але не втрачати спробу restore.
4. test_mamay_handoff.py: тест, що log() не падає, коли sys.stdout.write кидає OSError(22); тест, що helper повертає валідний файловий хендл у logs/ (через тимчасовий ROOT); існуючі тести далі проходять.


## LAB_LOG.md
Додати 1 короткий запис у кінці: що змінено і які перевірки пройшли (фактичні команди й результати).

# (історія попередніх ТЗ — нижче)
# TASK_SPEC — Mamay translator handoff (2026-12-23)

## Мета
Підключити локальний MamayLM-Gemma-3-27B-IT-v2.0-Q8_0.gguf як окремий backend перекладача, додати автоматичний handoff між поточною NemoChonk/Mistral 5 Nano на порту 10107 і Mamay, виконати запитаний прогін:

pipeline.py translate --only "Step 1/*" --limit 200 --force

Після завершення всіх перевірок і відновлення попередньої моделі вимкнути комп’ютер.

## Контекст
- PROJECT_GOAL.md прочитано; AGENTS.md і LAB_LOG.md у корені відсутні.
- pipeline.py вже підтримує --config; load_config() вирішує відносні шляхи від теки конфігурації.
- Поточний сервер: C:\basalt090, Python serve.server, port 10107, model NemoChonk-Nano-95B-A7B-Uncensored-MXFP4-MTP.basalt.
- Process tree містить вкладені процеси (basalt.exe serve → Python serve.server → Python serve.server → basalt.exe --serve). Wrapper має знайти кореневий процес за command line/model/port і зупиняти все дерево, не лише PID, який володіє портом.
- Mamay: C:\local_models\mamay\MamayLM-Gemma-3-27B-IT-v2.0-Q8_0.gguf (28 707 972 608 bytes).
- Локальний llama-server: C:\Users\andri\.unsloth\llama.cpp\build\bin\Release\llama-server.exe.
- Launcher для повернення поточної моделі: C:\basalt090\start_basalt_10107.bat.

## Файли й контрак
1. config.json: зберегти існуючий llm без змін; додати окремий mamay section із шляхами до GGUF, llama-server, launcher для restore, base_url/port, model alias, context/gpu layers/timeouts. Усі абсолютні шляхи — у конфігу, не в логіці.
2. translate_with_mamay.py (новий): Python 3.9+ stdlib wrapper.
   - читає config.json;
   - створює тимчасовий config у корені проєкту з llm, заміненим на Mamay, і передає pipeline.py через --config; original config не змінюється;
   - зупиняє process tree поточного сервера 10107;
   - запускає Mamay через llama-server на окремому port 10108, чекає /health;
   - робить короткий smoke-test chat/completions і перевіряє відповідь;
   - за замовчуванням запускає pipeline.py translate --only "Step 1/*" --limit 200 (дозволити параметри wrapper для повторного використання); `--force` додається лише явно.
   - у finally зупиняє Mamay process tree, видаляє temp config і відновлює попередню модель через launcher; чекає health і перевіряє /v1/models;
   - пише зрозумілий log у logs/ і повертає ненульовий код при помилці.
3. test_mamay_handoff.py: narrow tests для temporary config, pipeline args і success/failure restoration без реального GPU.
4. PROJECT_GOAL.md: короткий розділ про Mamay handoff; LAB_LOG.md: 3–5 рядків результату; проектна memory index за можливості.

## Обмеження
- Не змінювати оригінальні .rpy/.rpa гри; --force застосовується лише до вибраних Step 1 рядків.
- Не запускати інші важкі GPU-скрипти.
- Не ставити питання користувачу; найпростіший робочий варіант.
- Не залишати тимчасові конфігурації, Mamay-процеси або незбережені background jobs після завершення.
- Після успішного run і restore виконати Shutdown /s /t 0 (або короткий таймер) у кінці.

## Перевірка
- Python syntax/unit tests для wrapper і pipeline; за потреби PowerShell parser для launcher.
- Живий smoke-test Mamay і фактичний requested pipeline run.
- Після wrapper: GET http://127.0.0.1:10107/v1/models показує відновлену NemoChonk model.
- Фінальний статус і shutdown — за результатами реальних команд, без вигаданого DONE.

## Наступний вузький експеримент після живого прогону (2026-12-23)
Живий run показав: Mamay запустився, /health + /v1/models + smoke chat OK; pipeline обробив 90/200 рядків у першому файлі, але зовнішній 2-годинний timeout перервав run. У logs/mamay_handoff.log зафіксовано pipeline exit 120 і cleanup/restore errors [Errno 22] Invalid argument; Nemo після цього фактично запустився, але залишився cmd.exe від launcher з pause. Mamay-процесу і temp config після завершення немає.

За зразком D:\llm\animation\tools\gpu_handoff.ps1 додати/перевірити:
- overall pipeline timeout у mamay.config (розумний default, наприклад 21600 s), окреме зупинення process tree pipeline при timeout; не покладатися лише на зовнішній timeout shell;
- детальний traceback для cleanup/restore помилок, щоб не masking original failure;
- launcher restore запускати як окремий minimized/detached process (аналог Start-Process -WindowStyle Minimized), з stdin=DEVNULL, щоб pause не залишавcmd.exe як dangling process; зберегти root-tree taskkill для старого Nemo і health/models verify;
- narrow GPU-free tests для timeout і cleanup/restore;
- після unit tests архітектор окремо робить короткий live smoke з --limit 2, потім лише після успіху повний requested run. Не запускати full 200 у @coder.

## Наступний вузький експеримент: захист VAR-плейсхолдерів (2026-12-23)
Повний requested run завершився з кодом 0, Mamay cleanup і restore Nemo спрацювали, але один рядок не був записаний через «втрачено або продубльовано [[VAR_0]]». Фактичний рядок: [qiu.nickname] у fall_end1.rpy. Потрібен narrow GPU-free експеримент лише для parser/protect/restore і retry логіки: відтворити цей рядок, знайти причину втрати placeholder, додати regression-тест і мінімальний фікс. Не змінювати оригінальні .rpy/.rpa, не запускати реальні сервери й full 200 у @coder. Після unit tests архітектор окремо вирішує targeted live retry без --force для вже закешованих рядків.

Конкретний контракт для @coder:
- Не послаблювати restore(): обов'язкові VAR/TAG мають залишатися строго перевіреними.
- Додати до SYSTEM коротке правило: виводити лише [[VAR_n]]/[[TAG_n]] плейсхолдери, ніколи сирі values з vars/conditions; зберегти існуючі правила.
- Додати сирий uk до last/podробиць помилки в translate_batch(), щоб майбутній log показував missing vs duplicated без зміни API.
- Додати mocked ask_llm regression tests у test_pipeline.py: missing/duplicate VAR, missing/reordered conditional TAG, optional pronoun, retry missing -> correct і збереження старого/cache перекладу. Без GPU, нових залежностей і реальних серверів.
- Запустити python -m py_compile і python -m unittest -v test_pipeline.py test_mamay_handoff.py; оновити LAB_LOG.md фактичними результатами.
