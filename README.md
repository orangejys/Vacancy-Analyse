# Vacancy Analyse

Telegram-бот и Mini App на Gradio для поиска IT-вакансий в России. Поиск работает по локальной SQLite-базе. Можно указать должность, навыки и регион, а приложение покажет подходящие объявления и ссылки на них. У близких по навыкам вакансий появится подсказка, что стоит подтянуть.

## Первый запуск на Windows

Открой PowerShell в папке с `app.py`. Создай окружение и установи зависимости. Если у тебя уже есть рабочая `.venv` для этого проекта, переходи к настройке `.env`.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m scripts.import_jobs --snapshot data/vacancy_updates.json
.\.venv\Scripts\python.exe app.py
```

Открой [http://localhost:7860/app/](http://localhost:7860/app/). Для проверки введи «Python и SQL» или нажми «Найти вакансии» с пустым полем. Снимок от 17 декабря 2026 года содержит 548 записей, у четырёх есть отметка об удалёнке. Свежий снимок при импорте заменяет более старые записи того же источника.

## Telegram

Впиши токен бота в `.env`. Для демонстрации останови `app.py` и запусти:

```powershell
.\.venv\Scripts\python.exe preview.py
```

Впиши выданную HTTPS-ссылку целиком в `MINI_APP_URL`. Во втором терминале запусти:

```powershell
.\.venv\Scripts\python.exe bot.py
```

Отправь боту `/start` и нажми кнопку открытия. При постоянном размещении используй HTTPS-адрес веб-приложения с путём `/app/`. Для запуска из профиля бота компактный режим настраивается через @BotFather или параметром `mode=compact` в прямой ссылке. [Документация Telegram](https://core.telegram.org/bots/webapps).

## E5 и OpenRouter

По умолчанию поиск использует TF-IDF. Для семантического поиска установи зависимости из `requirements-ml.txt` и укажи `RETRIEVAL_BACKEND=e5` в `.env`. Для PyTorch можно использовать сборку CPU. При первом запуске E5 скачает модель и построит индекс.

OpenRouter работает и с TF-IDF, и с E5. Для объяснений в Mini App укажи `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `TELEGRAM_BOT_TOKEN` и `ALLOW_PUBLIC_LLM=true`. После изменения настроек перезапусти приложение.

## Обновление вакансий

```powershell
.\.venv\Scripts\python.exe -m scripts.import_jobs --source all
```

Команда обновляет «Работу России» и Хабр Карьеру. Если источник недоступен, сохраняется его предыдущий снимок. После импорта перезапусти приложение и бота. База SQLite создаётся локально из JSON. [Подробнее об источниках](data/SOURCES.md).

## Коммит поверх существующего репозитория

Перенеси файлы из архива в уже клонированную папку `Vacancy-Analyse` с каталогом `.git`. Если первый коммит уже отслеживает локальную SQLite-базу и сертификат Gradio, убери их из индекса. Файлы останутся на компьютере.

```powershell
git rm --cached --ignore-unmatch -- .gradio/certificate.pem data/vacancies.db
git add -A
git diff --cached --stat
git status --short
```

В списке будут файлы проекта, шаблон `.env.example` и JSON-снимок. После проверки сделай коммит.

```powershell
git commit -m "Improve vacancy search and update data"
git push
```
