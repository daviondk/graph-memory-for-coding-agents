# Подтверждающая выборка исходных Git-историй

Шесть библиотек включены в заранее определённом порядке. Их публичные головные SHA закреплены общей операцией до извлечения истории. Список сверили с 84 прежними проектами с учётом первой панели R62. Также проверены 716 предыдущих текстовых файлов и архивов. Совпадений канонических имён проектов нет. [Протокол](PROTOCOL_RU.md) · [Зафиксированные SHA](heads.json) · [Реестры исключения](selection.json)

| Проект | Основная функция | Закреплённая ревизия |
|---|---|---|
| towncrier | Заметки к выпускам | [bbb4eef8](https://github.com/twisted/towncrier/commit/bbb4eef8394940eddeba4f934a907e4ea4cbf2ce) |
| mccabe | Цикломатическая сложность программ | [7f9921b7](https://github.com/PyCQA/mccabe/commit/7f9921b7c4eef88d3926b94d8b52f732255833db) |
| pymdown-extensions | Расширения Markdown | [408ae662](https://github.com/facelessuser/pymdown-extensions/commit/408ae6629f0c2a334b0fa3c05877f9365bd00081) |
| python-docx | Формат документов Word | [e4545460](https://github.com/python-openxml/python-docx/commit/e45454602b53e8e572b179ccf1c91093ec9f4ed7) |
| typeguard | Проверка типов Python | [92006ce6](https://github.com/agronholm/typeguard/commit/92006ce61d260a43dc650bff972b3eb04c3481eb) |
| pyproject-hooks | Интерфейс сборки пакетов | [184c9f56](https://github.com/pypa/pyproject-hooks/commit/184c9f56a87ede1276a5b33f5024204adb792cd2) |

Проверка сырых объектов Git воспроизвела все списки путей, а независимая повторная загрузка шести SHA дала идентичный результат. Число загруженных объектов blob равно нулю. На момент передачи этой панели показатели алгоритмов памяти не вычислялись. Исходная выборка целевая и охватывает несколько небольших проектов экосистемы Python. [Хронологический архив событий](events.json.gz) · [Проверка объектов](raw-objects.json)

Архив совместим с первой панелью R62. Каждая запись содержит SHA коммита и отсортированные имена изменённых Python-файлов. Размер файла 102 875 байт. SHA-256 архива `2ac0ec02a40e6bf2e2cc7578f480d98b9ebe24bf317e0733612c4230957b8189`. После загрузки репозитория запустите `python -B experiments/graph_memory_round62/confirmation/cohort.py local` для локальной сверки или `python -B experiments/graph_memory_round62/confirmation/cohort.py network` для повторного извлечения по закреплённым SHA. [Контрольные суммы](seal.json) · [Скрипт сбора](cohort.py)
