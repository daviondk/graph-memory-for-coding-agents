# Готовность к парному запуску SWE-ContextBench Lite

На машине есть рабочий авторский оценщик и три уже испытанных окружения для четырёх формулировок. Среди 95 остальных задач Lite ни одного точного тега в проектных Docker-кешах не найдено. Для двух новых задач pytest удалось установить небольшую стоимость сетевой догрузки. При сравнении full с recall_five эти задачи получают побайтно одинаковый вход. Их можно использовать для проверки конвейера. Измерить эффект выбора памяти позволяет подмножество из 16 задач с различающимися входами. [Парное сравнение](REPORT_RU.md) · [Прежние официальные прогоны](../../../memory_next/repair/grading/README_RU.md)

| Задача | Базовый коммит | Недостающие слои | Сжатых байт к загрузке | Полный объём слоёв |
|---|---|---:|---:|---:|
| pytest-dev__pytest-10341 | `2f7415cfbc4b6ca62f9013f1abd27136f46b9653` | 5 из 18 | 77 556 584 | 821 732 661 |
| pytest-dev__pytest-9358 | `4964b468c83c06971eb743fbc57cc404f760c573` | 6 из 18 | 74 601 007 | 862 114 996 |
| django__django-26486, первая из 16 | `c339a5a6f72690cd90d5a653dc108fbb60274a20` | 7 из 16 | 450 851 171 | 1 238 365 064 |

У двух задач pytest все 11 недостающих слоёв различны, суммарно 152 157 591 байт. Указана сумма полей `layers[].size` для сжатых слоёв, отсутствующих в реестре `overlay2` гостевого Docker. Конфигурации и манифесты дают небольшой дополнительный сетевой расход. В момент проверки на D было 98 840 576 свободных байт. Потребность растущего VHDX во время распаковки и запуска тестов не измерялась. Ни одна новая задача в этом осмотре не исполнялась.

**Проверка кешей.** Активный Docker Desktop 29.3.1 вернул четыре образа, ноль контейнеров и ноль томов. Ни один образ не принадлежит `jiayuanz3/swecontextbench`. У отдельной остановленной WSL `CodexX20MSR` прочитан в режиме `rb` файл `D:/CodexResearch/x20-msr-range/linux/ext4.vhdx` без загрузки гостевой ОС. В его `/var/lib/docker/image/overlay2/repositories.json` нашлись авторские теги для `pallets.flask-4039`, `psf.requests-2344`, `psf.requests-3359` и `psf.requests-3481`. Последние два ссылаются на один образ. В `D:/CodexResearch/x20-repair-checkouts` сохранены архивы трёх соответствующих базовых состояний. Из официального локального Parquet прочитаны лишь колонки `instance_id`, `repo` и `base_commit`. Только четыре названные формулировки среди 99 относятся к Flask и Requests. [Официальный датасет](https://huggingface.co/datasets/jiayuanz3/SWEContextBench/tree/12c65bd15e2559bc808065565e941ee7bbbd008f) · [Закреплённый оценщик](https://github.com/jiayuanz3/SWEContextBench/blob/12ad6ab14e18e9378e1e293c9edbc3f7ce43d27b/swebench_memory/harness/run_evaluation.py)

**Проверка размера.** Анонимно запрошены только JSON-манифесты Docker Registry. Их digest для трёх строк таблицы по порядку — `b24203d851a2fc4b672de4e909439e00386bc05202cadeadffb5e0df9c3328f9`, `7698c43d2242994ad7d9fdd14e53578258859acc115b70afed3b8b958af0fa98`, `96bb5115768bb604f52ed612009a1f5dd1e2abb1da3b50d7e62b35d7b6ecc8ca` (SHA-256). Для каждого слоя сопоставлен digest с 57 именами из `/var/lib/docker/image/overlay2/distribution/diffid-by-digest/sha256`. В контрольном локальном теге `psf.requests-3359` обнаружены все 18 слоёв. Числа относятся к кешу `CodexX20MSR`. Перенос в другой Docker Engine потребует повторного подсчёта. [Публичный реестр образов](https://hub.docker.com/r/jiayuanz3/swecontextbench/tags)

Команды осмотра активного Desktop из PowerShell. Понижение версии клиентского API до 1.47 обошло ошибку 500 при перечислении образов. Для повторного получения манифестов годится `docker manifest inspect jiayuanz3/swecontextbench:<тег>`. Эта команда обращается к реестру.

```powershell
docker context ls
docker info --format '{{.Name}} {{.Images}} {{.Containers}}'
$env:DOCKER_API_VERSION='1.47'
docker image ls --format '{{.Repository}}:{{.Tag}}'
docker volume ls
wsl --list --verbose
Get-PSDrive D
```

