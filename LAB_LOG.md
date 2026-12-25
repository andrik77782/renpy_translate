2026-12-23 Mamay handoff: додано translate_with_mamay.py — окремий backend 10108, smoke chat, temp --config, finally cleanup/restore; nested Nemo tree зупиняється через root taskkill /T /F без unrelated Python.
Змінені config.json (llm збережено, додано mamay), PROJECT_GOAL.md, test_mamay_handoff.py та проектний memory index; повний 200-рядковий переклад не запускався.
Перевірки OK: python -m py_compile translate_with_mamay.py pipeline.py; python -m unittest -v test_mamay_handoff.py (3 тести); python -m unittest -v test_pipeline.py (1 тест). Помилка лише в початковій PowerShell-команді через && у PS 5.1, повторено через ;.
Статус: OK для коду й GPU-free тестів. Ризики/незавершене: живий Mamay smoke, фактичний run, відновлення Nemo і shutdown виконує архітектор після рев’ю.
2026-12-23 Вузький експеримент: додано mamay.pipeline_timeout=21600, власний overall timeout pipeline із taskkill /T /F, traceback cleanup/restore та detached/minimized restore launcher із DEVNULL; original llm не змінено.
Змінені translate_with_mamay.py, config.json і test_mamay_handoff.py; root-tree taskkill для Nemo та health/models verify збережено, реальні сервери під unit tests не запускалися/не зупинялися.
Перевірки OK: python -m py_compile translate_with_mamay.py pipeline.py test_mamay_handoff.py; python -m unittest -v test_mamay_handoff.py (7 тестів); python -m unittest -v test_pipeline.py (1 тест; ResourceWarning про unclosed socket).
Додаткова GPU-free probe temporary pause.bat через start_restore_launcher: launcher exit 0, remaining launcher processes [] після 2 s; тимчасові файли видалено.
Статус: OK для GPU-free коду й тестів. Full 200 і живий restore не запускалися; фактичне відновлення Nemo залишається ризиком для live smoke архітектора.
2026-12-23 Експеримент 1 (guardrail CPU-fallback): start_mamay повертає (process, offset), read_server_log читає лише нові байти; додано mamay_fit_problem, last_eval_tokens_per_second і VRAM/speed guardrails у run_handoff; mamay.min_tokens_per_second=5.0, llm не змінено; додано GPU-free тести.
SDK Python py_compile translate_with_mamay.py pipeline.py test_mamay_handoff.py — exit 0.
SDK Python unittest test_mamay_handoff.py та test_pipeline.py — не запустилися: No module named unittest (pythonw.exe).
System Python unittest test_mamay_handoff.py — Ran 12 tests, OK; test_pipeline.py — Ran 1 test, OK (ResourceWarning unclosed socket).
Статус: OK для коду й GPU-free тестів через system Python; живі Mamay/Nemo/pipeline не запускалися, SDK unittest має середовищний FAIL.
2026-12-23 Експеримент 2 (демаскування VAR): restore замінює один літерал VAR на плейсхолдер лише за умови ph==0 і literal==1; дублі та справжня втрата і далі відхиляються, у failures додається сирий уривок моделі до 160 символів.
Змінені pipeline.py, test_pipeline.py і PROJECT_GOAL.md; додано regression-тест на реальний рядок [qiu.nickname]. Оригінальні .rpy/.rpa, translate_with_mamay.py і config.json не змінювалися; живі сервери не запускалися.
Перевірки OK (system Python): python -m py_compile pipeline.py test_pipeline.py; python -m unittest -v test_pipeline.py — 2 тести OK; python -m unittest -v test_mamay_handoff.py — 12 тестів OK.
Статус: OK для GPU-free коду й тестів; живий переклад/lint не виконувалися. У test_pipeline.py зберігся ResourceWarning про unclosed socket.
2026-12-23 Експеримент 3 (борг): захист stdio wrapper — додано open_child_log(), явні stdin/stdout/stderr і close_fds для дочірніх процесів, захищені print/flush та збір inspection errors у cleanup; pipeline.py, test_pipeline.py і config.json не змінювалися.
Змінені translate_with_mamay.py і test_mamay_handoff.py; додано GPU-free тести для OSError(22), тимчасового ROOT, Popen stdio та cleanup inspection.
Перевірки (system Python): py_compile translate_with_mamay.py test_mamay_handoff.py — exit 0; unittest test_mamay_handoff.py — 16 tests OK; unittest test_pipeline.py — 2 tests OK (існуючий ResourceWarning unclosed socket).
Статус: OK для GPU-free коду й тестів; живі Mamay/Nemo/pipeline не запускалися.
2026-12-23 Впровадження обов’язкового {ukg=...}: додано untagged_gender, перевірки restore/check_files, стійкий GENDER_RPY і нове правило SYSTEM; у glossary.json доповнено player.rule.
Змінені pipeline.py, glossary.json і test_pipeline.py; додано 4 GPU-free тести для restore, helper, GENDER_RPY і check_files.
Перевірки OK (system Python): py_compile pipeline.py test_pipeline.py; unittest test_pipeline.py — 6 тестів OK; test_mamay_handoff.py — 16 тестів OK; glossary.json — валідний JSON. Перший прогін не ловив «Ти уявив…», додано ellipsis (…) до крайової пунктуації helper.
Статус: OK для GPU-free коду й тестів. Живі Mamay/Nemo/pipeline і renpy lint не запускалися; зберігся попередній ResourceWarning unclosed socket у test_all.
2026-12-23 Точковий фікс ukg: GENDER_WORD без суфіксів -ло/-лося, додано GENDER_SKIP для знов/ніколи/інколи, продовження сканування та зупинка на «ніколи не» й -ло/-лося; додано крайові тести.
Перевірки OK (system Python): py_compile pipeline.py test_pipeline.py; test_pipeline.py — 7 тестів OK; test_mamay_handoff.py — 16 тестів OK; реальний check_files — errors 23, empty 48726. Сервери/LLM/lint не запускалися.
2026-12-23 Корекція ukg: прибрано зайві зупинки skipped/-ло, untagged_gender приведено до точного варіанта; py_compile OK, test_pipeline.py — 7 тестів OK, test_mamay_handoff.py — 16 тестів OK, реальний check_files — errors 23 (бачила, йшла, уявив, здригнувся, робив, був, сказав, пообіцяв, міг, намагався, ігнорував, розумів, знав, чекав, помахав, чув, могла).
2026-12-23 fall_end1.rpy повернуто до оригінального шаблону Ren'Py (перегенеровано pipeline.py templates після видалення tl-файлу; 0 заповнених, 0 ukg, errors 0); бекап не використовувався; cache не змінювався.
2026-12-23 cache\translations.jsonl очищено (0 байт, 420 рядків fall_end1 видалено; бекап у cache\backups\... не змінювався); check_files errors 0.
2026-12-24 Аудит після push 6864f95: pipeline.py виправлено --limit, стійке читання кешу, унікальні atomic tmp та cleanup, style-header parsing і підрахунок незмінних translatable-рядків; test_pipeline.py доповнено 6 regression-тестами; gen_templates.py видалено, README.md доповнено Mamay handoff.
Перевірки OK (system Python): python -m py_compile pipeline.py test_pipeline.py test_mamay_handoff.py; python -m unittest -v test_pipeline.py — 32 тести OK; python -m unittest -v test_mamay_handoff.py — 24 тести OK. Живі LLM/GPU/Ren'Py не запускалися; config.json не змінювався.
Статус: OK для GPU-free коду й тестів.
2026-12-24 GPU-free validate/lint/build + чиста тестова копія: robocopy exit 1 (2245 файлів), config test_game_dir; початкові validate/build exit 1 через 21 помилку (успадковані попередження гри), додано new_tl_lint_lines + regression-тест; фінальні validate/build exit 0, errors 0, empty 48940.
Змінені pipeline.py, test_pipeline.py, LAB_LOG.md; zip build/ukrainian_patch.zip — 103 записи (98 .rpy + fonts/OFL), тестова копія D:/llm/renpy_test_game — 103 файли, SHA-256 збіг; lint тестової копії exit 0, Traceback 0.
Перевірки OK (system Python): py_compile ... exit 0; unittest test_pipeline.py test_mamay_handoff.py — 57 тестів OK. LLM/GPU/translate/GUI не запускалися, оригінальна Steam-гра не змінювалася, commit/push не робився. Статус: OK.
2026-12-24 Живий короткий прогін translate --only "Step 1/*" --limit 20 (без --force): Nemo вже слухав 10107, модель nemochonk-nano-95b-a7b-uncensored-mxfp4; GPU 15082/16303 MiB до й 15086/16303 MiB після; exit 0, 264.594 s, прогрес 10/20 і 20/20, НЕ ПЕРЕКЛАДЕНО 0.
Змінені workspace/game/tl/ukrainian/Step 1/fall_ended/fall_end1.rpy і cache/translations.jsonl (20 рядків, 7844 байта); validate exit 0 за 24.604 s — помилок 0, неперекладених 48915; scan exit 0 — рядків 48940, перекладено 20.
Перші 20 пар перевірені: плейсхолдери/теги й VAR збережені, line_errors 0; {ukg=...} у видимому прикладі 0; помітні кальки/форми: «не рідко», «Цю теж був», «Тамарак мала», «Цю вирішив». Nemo не зупиняли, Mamay/build/force не запускали, commit/push не робили.
Статус: OK для живого прогону й validate/scan; якість перекладу потребує окремої редакторської перевірки.
2026-12-24 Якість промпта/глосарія + batch_size=20: glossary.json додано "Acorn Road": "Ейкорн-Роуд"; SYSTEM у pipeline.py — 3 правила (природна українська/кальки, правопис прислівників і узгодження, транслітерація за Glossary); config.json batch_size 10→20, llm/mamay без змін.
Живий translate --only "Step 1/*" --limit 40 (без --force) на Nemo 10107: exit 0, 967.185 s; батчі по 20 рядків ≈738.9 s і ≈228.3 s (прогрес 20/40, 40/40), failures 0, НЕ ПЕРЕКЛАДЕНО 0, нових {ukg=...} 0; cache 60 рядків.
validate exit 0 — errors 0, empty 48875; scan --only "Step 1/*" exit 0 — рядків 21490, перекладено 60. py_compile exit 0; unit tests 57 OK.
Приклади нових пар: “I wanna see the special thing!!” → “Я хочу побачити те особливе!!”; “Qiu scratched the spot…” → “Цю почісав місце…” (потребує корекції); “That’s boring.” → “Це нудно.” Старі 20 без --force не перезаписувалися, тому «не рідко», «Цю теж був із велосипедом» і «Ейкорн-Роуд» залишилися в попередніх рядках. Nemo не зупиняли; Mamay/build/force/GUI не запускали; commit/push не робили.
Статус: OK для коду, тестів, живого прогону й validate/scan; якість нових перекладів потребує редакторської перевірки.
2026-12-24 Пробний batch_size=40, --limit 80 на Nemo: config.json batch_size 20→40 (llm/mamay без змін); Nemo вже слухав 10107, модель nemochonk-nano-95b-a7b-uncensored-mxfp4; живий translate без --force — pipeline exit 0, 2974.595 s, батчі 2826.649 s (40/80) і 147.928 s (80/80), failures/НЕ ПЕРЕКЛАДЕНО 0, retry-помилок у stdout 0; cache 140 рядків.
Тимчасові helper/wrapper: початкові SyntaxError/TypeError у dump_new_pairs_80.py усунуто; wrapper exit 1 через OSError(22) при записі temp log після завершення pipeline; код pipeline не змінювався.
validate exit 0 — errors 0, empty 48795; scan --only "Step 1/*" exit 0 — рядків 21490, перекладено 140.
Статус: OK для живого прогону й validate/scan; GPU-free тести не запускалися, якість нових перекладів потребує редакторської перевірки. Nemo не зупиняли; Mamay/build/force/GUI не запускали; commit/push не робили.
2026-12-24 Step 1 --limit 200, batch_size=40 на Nemo 10107: translate без --force exit 0, 1233.105 s; батчі 575.410 / 278.801 / 82.835 / 68.146 / 227.891 s (40/200…200/200), failures/НЕ ПЕРЕКЛАДЕНО/retry 0; cache 340 рядків.
validate exit 0 — errors 0, empty 48595; scan --only "Step 1/*" exit 0 — 21490 рядків, перекладено 340. Нові 200: line_errors 0, {ukg=...} 0; видимі кальки/неточності потребують редакторської перевірки.
Статус: OK для живого прогону й validate/scan; код не змінювався, Nemo не зупиняли; Mamay/build/force/GUI не запускали; commit/push не робили.
2026-12-24 Mamay Q4 GPU-free: додано правила SYSTEM, slash_gender у restore/line_errors, fallback taskkill/netstat і readiness restore; config mamay.context=8192, gpu_layers=50, min_tokens_per_second=5.0, batch_size=20 (gguf/llm без змін).
Змінені pipeline.py, test_pipeline.py, translate_with_mamay.py, test_mamay_handoff.py, config.json; живі LLM/Mamay/Nemo не запускали, commit/push не робили. У posix-тесті виявлено відсутній Windows signal.SIGKILL (використано fallback 9). py_compile exit 0; unittest 65 тестів OK; validate exit 1 (очікувано) — 2 помилки слеш-форм у fall_end1.rpy, рядки не перекладали.
Статус: OK для GPU-free коду й тестів; детектор слеш-форм підтверджено.
2026-12-24 Видиме вікно відновленого Nemo: start_restore_launcher на Windows тепер через cmd /c start із видимим внутрішнім cmd, < nul і DEVNULL лише для зовнішнього wrapper; POSIX-поведінка без змін.
Змінені translate_with_mamay.py, test_mamay_handoff.py; GPU-free fake .bat підтвердив виконання й вихід pause, початкова помилка quoting шляху з пробілом виправлена; живі 10107/10108 не запускали/не зупиняли, TASK_SPEC.md не чіпали, commit/push не робили.
Перевірки OK (system Python): py_compile translate_with_mamay.py test_mamay_handoff.py — exit 0; python -m unittest test_mamay_handoff.py test_pipeline.py — 66 тестів OK. Статус: OK.
2026-12-24 Фікс гонки stop_process_tree: живий 09:25 PID 5896 після успішного taskkill /T /F отримав rc=255 "There is no running instance of the task." і ctypes OSError errno 5; додано process_alive, ідемпотентні stop_process_tree/stop_original_server.
Змінені translate_with_mamay.py, test_mamay_handoff.py; додано 5 GPU-free regression-тестів; живі сервери/launcher 10107/10108 не чіпали, TASK_SPEC.md не чіпали, commit/push не робили.
Перевірки OK (system Python): python -m py_compile translate_with_mamay.py test_mamay_handoff.py; python -m unittest test_mamay_handoff.py test_pipeline.py — 71 тест OK. Статус: OK.
2026-12-24 Правило «ти» + player_formal: додано speaker-передачу у restore/line_errors/cmd_translate/check_files і 2 GPU-free тести; py_compile OK, unittest 73 OK; validate exit 1 — 12 помилок «ви»-форм у fall_end1.rpy, неперекладених 48504 (очікувалося 30, фактично 12). Живі 10107/10108 не чіпали, .rpy не редагували, commit/push немає. Статус: OK для коду/тестів; validate FAIL очікувано.
2026-12-24 Валідатор «ви» + stray_branch: розширено FORMAL_PLURAL (of you, you and…, групові your…), додано детектор однолітерних/артикльових гілок у restore/line_errors і реальні regression-тести; змінені pipeline.py, test_pipeline.py, TASK_SPEC.md і .rpy не редагували, живі 10107/10108 не чіпали, commit/push немає.
Перевірки OK (system Python): python -m py_compile pipeline.py test_pipeline.py — exit 0; python -m unittest test_pipeline.py test_mamay_handoff.py — 76 тестів OK. Первинний test_stray_branch на raw tags давав втрачений [[TAG_0]], тест переведено на placeholders.
validate exit 1 (очікувано): помилок 8, неперекладених рядків 48504; хибні спрацювання на рядках 259/715/889 зникли, нова помилка зайвого артикля — рядок 25 (id 3). Статус: OK для GPU-free коду й тестів; validate FAIL через наявні переклади.
2026-12-24 Gemini API llm-шар: додано api_key_env, 429 Retry-After/rate_limit_wait + rate_limit_retries, min_interval_seconds і строгий ukg_errors; змінено pipeline.py/test_pipeline.py (+5 GPU-free тестів), py_compile OK, unittest 81 тест OK; validate exit 1 — 8 помилок, 48504 неперекладених рядків (config/.rpy/живі сервери не змінювалися). Статус: OK для коду й GPU-free тестів; validate FAIL через наявні переклади.
2026-12-24 Ретрай з note + авто-схлопування {ukg=X|X|X} + RATE_LIMIT_WAIT=30: pipeline.py/test_pipeline.py, 2 GPU-free тести; py_compile exit 0, unittest 83 тести OK; validate exit 1 (очікувано) — 2 помилки (fall_end1.rpy:13, :19), неперекладених 48504; config/.rpy/живі сервери не змінювалися, commit/push немає. Статус: OK для коду й GPU-free тестів; validate FAIL через наявні переклади.
2026-12-24 Gemini pool: fast-fail денної квоти (per day/PerDay), ощадливий split і pool-раннер; додано GPU-free regression-тести.
Змінені pipeline.py, test_pipeline.py, translate_gemini_pool.py, test_gemini_pool.py; під час тестів виправлено пріоритет % у імені temp config; config/.rpy/живі сервери не змінювалися, commit/push немає.
Перевірки OK: python -m py_compile pipeline.py translate_gemini_pool.py test_pipeline.py test_gemini_pool.py — exit 0; python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py — 93 тести OK. validate exit 1 (очікувано) — 1 помилка fall_end1.rpy:13, неперекладених 48325.
Статус: OK для GPU-free коду й тестів; живі LLM/GPU не запускалися. --limit передається кожному дочірньому запуску, раннер зупиняється на першому exit 0.
2026-12-24 Живий pool: 503 і хибні «ви»: player_formal нормалізує VAR-плейсхолдери та розпізнає X and you / You and X; додано regression-тести реальних рядків 1153/1657.
Змінені pipeline.py, test_pipeline.py та gitignored .mamay-config-gemini-pool.json (retries=8, gemini_pool.rate_limit_wait=30); config.json, .rpy і glossary.json не змінювалися.
Перевірки OK (system Python): py_compile pipeline.py test_pipeline.py translate_gemini_pool.py — exit 0; unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py — 94 тести OK. Мережу/живі сервери/validate/build не запускали, commit/push немає. Статус: OK.
2026-12-24 Порівняння двох локальних моделей: створено gitignored .mamay-config-nemo-compare.json і .mamay-config-gemma-compare.json; тимчасовий probe C:\Users\andri\AppData\Local\Temp\opencode\local_model_compare_probe.py виконав однаковий 4-рядковий batch послідовно Nemo → Gemma без зміни .rpy/cache/config.json.
Змінені лише нові compare-конфіги й logs/local_model_compare.json; Nemo 32.136 s — 3 успішних/1 невалідний рядок; Gemma 3.253 s — запит 503 через недостатній VRAM, 0 успішних/4 невалідних.
Перевірки OK: JSON усіх трьох файлів, git check-ignore для compare-конфігів і звіту; SHA-256 .rpy/cache/config.json не змінилися. Unit tests/validate/build не запускали, сервери не зупиняли/не перезапускали, commit/push немає.
Статус: OK для виконання probe; швидкість Gemma обмежена помилкою 503/VRAM.
2026-12-24 Gemma 10109 sequential probe (без Mamay): тимчасовий C:\Users\andri\AppData\Local\Temp\opencode\gemma_sequential_probe.py; зупинено лише ідентифіковані дерева попереднього Gemma 10109 і Nemo 10107, Mamay 10108 не чіпали.
Gemma запущено через видимий C:\basalt090\start_basalt_10109.bat; health/models OK; той самий payload SHA-256 7a9c48616df02b8117acbd7388632dd3a6dbc515f77530e02617ed017474fa4f; elapsed 14.354 s, успішних 0/4, невалідних 4/4 (усі «ви/вам» замість «ти»).
У finally зупинено лише Gemma 10109; Nemo відновлено через C:\basalt090\start_basalt_10107.bat і /v1/models підтвердив nemochonk-nano-95b-a7b-uncensored-mxfp4 зі status=loaded; final listeners: 10107 active, 10108/10109 empty.
Звіт logs/local_model_compare_gemma_alone.json; py_compile тимчасового script OK; SHA-256 .rpy/cache/config.json/glossary.json/.mamay-config-gemma-compare.json не змінилися; commit/push не робилися. Статус: OK для виконання probe; якість перекладу потребує корекції.
2026-12-25 GPU-free фікс множинного «ви» у fall_end1: FORMAL_PLURAL додано антецеденти two|three|four|five … people; regression-тести для fall_end1_824b3bd6 і fall_end1_c5f4e8f5, контроль «What had you done…» залишено.
Змінені pipeline.py, test_pipeline.py і LAB_LOG.md; config.json, glossary.json, .rpy, cache/translations.jsonl, TASK_SPEC.md і живі сервери 10107/10108/10109 не змінювалися; живий переклад, Mamay, lint/build і GUI не запускалися, commit/push немає.
Перевірки OK (system Python): python -m py_compile pipeline.py test_pipeline.py; python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py — 95 тестів OK. Помилок під час виконання не виникло.
Статус: OK для GPU-free коду й тестів; .rpy не редагувалися.
2026-12-25 Живий Nemo 10107: python pipeline.py translate --only "Step 1/prologue5b.rpy" --limit 40 без --force — exit 0 за 150.104 s, прогрес 40/40, failures 0; нові 40 рядків, усього у файлі 807/1362.
python pipeline.py validate — exit 0 за 21.948 s, помилок 0, неперекладених 47578; python pipeline.py scan --only "Step 1/prologue5b.rpy" — exit 0.
Оновлені пайплайном workspace/game/tl/ukrainian/Step 1/prologue5b.rpy й cache/translations.jsonl; TASK_SPEC.md, код, config.json, glossary.json і тести не редагувалися; Nemo не зупиняли/не перезапускали, Mamay/Gemma не використовували, commit/push немає.
Статус: OK для живого прогону, validate й scan; якість перекладу потребує редакторської перевірки.
2026-12-25 Документація: створено кореневий `AGENTS.md` із обов’язковим розділом «Backend для перекладу»: Nemo не використовується для live translation проєкту; живий переклад — через Mamay-handoff або явно обраний/налаштований backend.
Змінені мною лише `AGENTS.md` і `LAB_LOG.md`; код, config, тести, `.rpy`, cache, глосарій і `TASK_SPEC.md` не змінювалися; живий переклад, Mamay, lint/build, GUI, commit/push не виконувалися.
Перевірки: documentation-only, збірка/тести не запускалися; помилок під час створення правил не виникло. Статус: OK.
2026-12-25 Документація: оновлено правило backend для live translation — Gemma 4 26B A4B Ultra Uncensored (`gemma4-un`, порт `10109`, launcher `C:\basalt090\start_basalt_10109.bat`); Nemo (`10107`) і Mamay (`10108`, `translate_with_mamay.py`) для live translation не використовуються, інший backend лише після явного рішення користувача.
Змінені лише `AGENTS.md` і `LAB_LOG.md`; `TASK_SPEC.md`, код, config, тести, `.rpy`, cache та глосарій не редагувалися; живий переклад, Mamay, Nemo, lint/build і GUI не запускалися, commit/push немає.
Перевірки: documentation-only, збірка/тести не запускалися; помилок під час оновлення правил не виникло.
Статус: OK.
2026-12-25 Gemma 4 live-конфіг: створено gitignored `.mamay-config-gemma-live.json` на основі `config.json`; змінено лише transport-налаштування Gemma 4 на 10109 і top-level `retries=2`, решта налаштувань збережена.
Перевірки OK: `python -m json.tool .mamay-config-gemma-live.json` — exit 0; `git check-ignore .mamay-config-gemma-live.json` — exit 0; SHA-256 `config.json` і `TASK_SPEC.md` не змінилися.
Живі сервери, переклад, Mamay, Nemo, тести, lint/build і GUI не запускалися; код, `.rpy`, cache, глосарій і `TASK_SPEC.md` не змінювалися; помилок під час виконання не виникло; commit/push не робили.
Статус: OK.
2026-12-25 GPU-free regression для 4 рядків Gemma 100: живий Gemma 4 --limit 100 завершився exit 2 — 96 рядків пройшли, 4 залишилися без запису в .rpy через повідомлення валідатора; у кеші є всі 4, подальший validate exit 0.
Додано test_gemma100_real_pairs_accepted у test_pipeline.py з реальними парами a354a361, cf056133, 48f554ba, 5db1c062; поточні line_errors для всіх == [] і restore успішний, production pipeline.py не змінювався.
Початковий temp-probe дав ModuleNotFoundError через sys.path; після додавання проекту до sys.path усі 4 пари пройшли. Перевірка OK: python -m py_compile pipeline.py test_pipeline.py — exit 0.
Перевірка OK (system Python): python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py — 96 тестів OK. Мною змінено лише test_pipeline.py і LAB_LOG.md; config.json, .mamay-config-*.json, .rpy, cache/translations.jsonl, glossary.json, TASK_SPEC.md і живі сервери не змінювалися (TASK_SPEC.md уже мав незакомічені зміни архітектора).
Живий переклад, Mamay, Nemo, lint/build і GUI не запускалися; commit/push немає. Статус: OK.
2026-12-25 Відкат Gemma 4 на 26B A4B: повністю переписано C:\basalt090\start_basalt_10109.bat — модель llmfan46_gemma-4-26B-A4B-it-ultra-uncensored-heretic-NVFP4-F8.basalt, --kv fp8, --max-context 49152; дубль --kv int8 і 132072 прибрано.
Перевірено проектні текстові файли (крім .rpy/cache): зайвих згадок 31B/Heretic-v2/65465/132072 поза TASK_SPEC.md не знайдено; TASK_SPEC.md не змінювався.
Змінені C:\basalt090\start_basalt_10109.bat і LAB_LOG.md; pipeline.py, config.json, .mamay-config-gemma-live.json, .rpy, cache, glossary і тести не змінювалися; сервери/тести не запускали, помилок під час виконання не виникло, commit/push немає. Статус: OK.
2026-12-25 Стабільний контекст Gemma 4 26B: у C:\basalt090\start_basalt_10109.bat замінено --max-context 49152 на 32768, решта bat без змін.
Перевірка тексту: --max-context 32768 присутній, 49152 відсутній; код, config, .rpy, cache, glossary, тести й TASK_SPEC.md не змінювалися, сервери не запускалися, commit/push немає.
Помилок під час змін не виникло. Статус: OK.

2026-12-25 Gemma 4 26B: повернення 64K через --vram-reserve-mib 512.
Змінені C:\basalt090\start_basalt_10109.bat і LAB_LOG.md; --max-context 32768 → 65465, перед --grammar додано --vram-reserve-mib 512; решта bat без змін.
Перевірка тексту OK; код/config/.rpy/cache/glossary/тести/TASK_SPEC.md не змінювалися, сервери не запускалися, commit/push немає. Статус: OK.
2026-12-25 review/import за стабільним key: додано команди review/import-review, UTF-8 TSV-експорт, append-only cache/manual.jsonl і manual overrides у cmd_translate; додано 4 GPU-free regression-тести.
Змінені pipeline.py, test_pipeline.py і LAB_LOG.md; config.json, .mamay-config-*.json, .rpy, cache/translations.jsonl, glossary.json і TASK_SPEC.md не змінювалися; живі сервери, переклад, lint/build не запускалися, commit/push немає.
Перевірки OK (system Python): python -m py_compile pipeline.py test_pipeline.py — exit 0; python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py — 100 тестів OK. Додатковий CLI review із --only/--out завершився exit 0, TSV містив ключі en/uk.
Статус: OK.
2026-12-25 Повторний переклад за --keys: додано CLI-опцію FILE з одним key на рядок, вибірковий todo навіть для done-рядків і заборону --force; додано 2 GPU-free тести.
Змінені pipeline.py, test_pipeline.py і LAB_LOG.md; config.json, .rpy, cache/translations.jsonl, glossary.json і TASK_SPEC.md не змінювалися; сервери/LLM не запускалися, commit/push немає.
Перевірки OK (system Python): python -m py_compile pipeline.py test_pipeline.py — exit 0; python -m unittest test_pipeline.py test_gemini_pool.py test_mamay_handoff.py — 102 тести OK.
Статус: OK.
2026-12-25 Gemma 4 live-конфіг: у блоці llm змінено json_schema false → true й extra_body {} → {"reasoning_budget_tokens": 1024}; решта налаштувань без змін.
Змінені лише .mamay-config-gemma-live.json і LAB_LOG.md; config.json, інші .mamay-config-*.json, .rpy, cache, glossary, код і тести не змінювалися.
Перевірки OK: python -m json.tool .mamay-config-gemma-live.json — exit 0; git check-ignore .mamay-config-gemma-live.json — exit 0. Сервери/LLM/переклад не запускалися; commit/push не робилися.
Статус: OK.
2026-12-25 Документація: зафіксовано live-параметри Gemma 4 10109 (26B A4B, fp8, 65465, VRAM reserve 512, grammar; json_schema + reasoning_budget_tokens 1024) в AGENTS.md.
Змінені лише AGENTS.md і LAB_LOG.md; код, тести, конфіги, .rpy, cache та glossary не змінювалися; сервери/тести не запускалися, commit/push немає.
Перевірки: documentation-only; помилок під час редагування не виникло. Статус: OK.
