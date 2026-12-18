"""Run separately: python bot.py. No aiogram dependency: plain Telegram Bot API."""
import asyncio
import logging
from urllib.parse import urlparse

import httpx

from vacancy_app.config import settings

# httpx request logs contain a Telegram token in their URL; keep them disabled.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
"""Run separately: python bot.py. No aiogram dependency: plain Telegram Bot API."""
import asyncio
import logging
from urllib.parse import urlparse

import httpx

from vacancy_app.config import settings
from vacancy_app.service import VacancyService

# httpx request logs contain a Telegram token in their URL; keep them disabled.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

HELP_TEXT = (
    "Нажми «Открыть анализатор», чтобы найти IT-вакансии в России.\n\n"
    "В приложении введи запрос, укажи свои навыки и выбери фильтры "
    "по городу, уровню и удалёнке.\n\n"
    "/start — показать кнопку открытия приложения\n"
    "/help — показать эту справку"
)


async def main():
    if not settings.bot_token or urlparse(settings.mini_app_url).scheme != "https":
        raise SystemExit("Заполни TELEGRAM_BOT_TOKEN и MINI_APP_URL (HTTPS) в .env")
    base = f"https://api.telegram.org/bot{settings.bot_token}"
    keyboard = {"inline_keyboard": [[{"text": "Открыть анализатор ↗", "web_app": {"url": settings.mini_app_url}}]]}
    async with httpx.AsyncClient(timeout=40) as client:
        async def api(method, **params):
            response = await client.post(f"{base}/{method}", json=params)
            response.raise_for_status()
            data = response.json()
            if not data.get("ok"):
                raise ValueError("Telegram отклонил запрос")
            return data["result"]

        try:
            webhook = await api("getWebhookInfo")
            if webhook.get("url"):
                raise SystemExit("У бота настроен webhook. Для этого запуска нужен отдельный бот без webhook")
            await api("setChatMenuButton", menu_button={"type": "web_app", "text": "Вакансии", "web_app": {"url": settings.mini_app_url}})
        except (httpx.HTTPError, ValueError):
            raise SystemExit("Не удалось подключиться к Telegram: проверь токен и сеть") from None
        try:
            await api("setMyCommands", commands=[
                {"command": "start", "description": "Открыть бота"},
                {"command": "help", "description": "Как искать вакансии"},
            ])
        except (httpx.HTTPError, ValueError):
            print("Не удалось обновить меню команд. Команды доступны в чате.")
        print("Бот запущен. Открой его в Telegram и отправь /start. Ctrl+C — остановка.")
        offset = 0
        while True:
            try:
                updates = await api("getUpdates", offset=offset, timeout=25, allowed_updates=["message"])
                for update in updates:
                    offset = update["update_id"] + 1
                    message = update.get("message", {})
                    if message.get("chat", {}).get("type") != "private":
                        continue
                    chat_id = message["chat"]["id"]
                    text = message.get("text", "").strip()
                    command = text.split(maxsplit=1)[0].split("@", 1)[0] if text.startswith("/") else ""
                    if command == "/help":
                        answer = HELP_TEXT
                    elif command == "/start":
                        answer = "Привет! Нажми «Открыть анализатор», чтобы найти IT-вакансии."
                    else:
                        answer = "Чтобы найти вакансии, нажми «Открыть анализатор»."

                    try:
                        await api("sendMessage", chat_id=chat_id, text=answer[:4000], reply_markup=keyboard, link_preview_options={"is_disabled": True})
                    except (httpx.HTTPError, ValueError):
                        print("Не удалось доставить один ответ. Бот продолжает работу.")
            except (httpx.HTTPError, ValueError):
                print("Telegram временно недоступен. Повтор через 5 секунд.")
                await asyncio.sleep(5)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот остановлен")


async def main():
    if not settings.bot_token or urlparse(settings.mini_app_url).scheme != "https":
        raise SystemExit("Заполни TELEGRAM_BOT_TOKEN и MINI_APP_URL (HTTPS, с /app/) в .env")
    service = VacancyService(settings)
    base = f"https://api.telegram.org/bot{settings.bot_token}"
    keyboard = {"inline_keyboard": [[{"text": "Открыть анализатор ↗", "web_app": {"url": settings.mini_app_url}}]]}
    async with httpx.AsyncClient(timeout=40) as client:
        async def api(method, **params):
            response = await client.post(f"{base}/{method}", json=params)
            response.raise_for_status()
            data = response.json()
            if not data.get("ok"):
                raise ValueError("Telegram отклонил запрос")
            return data["result"]

        try:
            webhook = await api("getWebhookInfo")
            if webhook.get("url"):
                raise SystemExit("У бота настроен webhook. Для этого запуска нужен отдельный бот без webhook")
            await api("setChatMenuButton", menu_button={"type": "web_app", "text": "Вакансии", "web_app": {"url": settings.mini_app_url}})
        except (httpx.HTTPError, ValueError):
            raise SystemExit("Не удалось подключиться к Telegram: проверь токен и сеть") from None
        print("Бот запущен. Открой его в Telegram и отправь /start. Ctrl+C — остановка.")
        offset = 0
        while True:
            try:
                updates = await api("getUpdates", offset=offset, timeout=25, allowed_updates=["message"])
                for update in updates:
                    offset = update["update_id"] + 1
                    message = update.get("message", {})
                    if message.get("chat", {}).get("type") != "private":
                        continue
                    chat_id = message["chat"]["id"]
                    text = message.get("text", "").strip()
                    if text.startswith(("/start", "/help")):
                        answer = "Привет! Здесь IT-вакансии только в России. Напиши, какую работу ты ищешь, или открой приложение. В нём доступны фильтры, навыки и RAG-объяснение по базе."
                    elif text:
                        try:
                            result = await asyncio.to_thread(service.search, text)
                            answer = result.summary
                            for i, hit in enumerate(result.hits[:3], 1):
                                job = hit.job
                                answer += f"\n\n{i}. {job['title']} — {job['company']}\n{job['location']}\nИсточник: {job['source']}\n{job['url']}"
                            answer += "\n\nДля строгих фильтров открой приложение."
                        except ValueError as exc:
                            answer = str(exc)
                    else:
                        answer = "Напиши запрос текстом или открой приложение."
                    try:
                        await api("sendMessage", chat_id=chat_id, text=answer[:4000], reply_markup=keyboard, link_preview_options={"is_disabled": True})
                    except (httpx.HTTPError, ValueError):
                        print("Не удалось доставить один ответ. Бот продолжает работу.")
            except (httpx.HTTPError, ValueError):
                print("Telegram временно недоступен. Повтор через 5 секунд.")
                await asyncio.sleep(5)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот остановлен")
