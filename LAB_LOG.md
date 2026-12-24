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