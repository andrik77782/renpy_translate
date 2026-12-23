# Українізатор для Ren'Py (en -> uk)

## Підготовка (PowerShell, у теці проєкту)
1. `git clone https://github.com/CensoredUsername/unrpyc tools/unrpyc` (потрібно, лише якщо в грі .rpyc без .rpy).
2. Перед першим запуском скопіюйте приклад: `Copy-Item config.example.json config.json`. У `config.json` відредагуйте локальні шляхи, `base_url` і `model`. `test_game_dir` - окрема чиста копія гри для тесту (можна лишити порожнім).
3. Заповніть `glossary.json`.
4. `$py = "D:\renpy-sdk\x\renpy-8.6.2-sdk\lib\py3-windows-x86_64\python.exe"`

## Робота
    & $py pipeline.py extract
    & $py pipeline.py templates
    & $py pipeline.py scan                      # обсяг і змінні [..]
    & $py pipeline.py translate --limit 20      # ПЕРШИЙ ПРОГІН (короткий, для оцінки якості перекладу перед повним запуском)
    & $py pipeline.py translate                 # решта; можна переривати
    & $py pipeline.py build --allow-partial     # перевірка + lint + zip

`all` = extract, templates, translate, build.
`--only "step1*"` перекладає вибрані файли.

## Що варто знати
- Ручні правки в .rpy не перезаписуються. `--force` замінює їх, тож спершу зробіть копію.
- Після зміни глосарія вже перекладене не оновлюється (потрібен `--force`).
- Кеш: `cache/translations.jsonl`.
- `keep_fonts`: маски шрифтів, які не треба замінювати (іконки).
- Без `--allow-partial` збірка зупиняється, якщо є порожні рядки. З ним вони лишаються англійською.
- Лапки в тексті пайплайн екранує сам, а не ховає в плейсхолдери.
- Кеш у JSONL, а не SQLite: вбудований Python SDK може не мати sqlite3.
