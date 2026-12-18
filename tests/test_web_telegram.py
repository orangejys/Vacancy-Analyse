"""Проверки веб-формы, подписи и команд Telegram."""

import hashlib
import hmac
import json
from dataclasses import replace
from runpy import run_path
from urllib.parse import urlencode
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from vacancy_app.config import ROOT, Settings
from vacancy_app.db import load_corpus
from vacancy_app.telegram_auth import verify_init_data


@pytest.fixture
def web_client(monkeypatch, bundled_db):
    """Открыть тестовое веб-приложение с временной базой."""
    settings = replace(
        Settings(), db_path=bundled_db, backend="tfidf", bot_token="",
        openrouter_key="", llm_model="", allow_public_llm=False,
    )
    monkeypatch.setattr("vacancy_app.config.settings", settings)
    app = run_path(str(ROOT / "app.py"))["app"]
    with TestClient(app) as client:
        yield client


def submit_search_form(client, *, query="", profile="", remote_only=False):
    """Запустить событие Gradio тем же HTTP-маршрутом, что и форма."""
    config = client.get("/app/config")
    config.raise_for_status()
    search = next(event for event in config.json()["dependencies"] if event["api_name"] == "run")
    assert {event[1] for event in search["targets"]} == {"click", "submit"}
    session_hash = uuid4().hex
    response = client.post("/app/gradio_api/queue/join", json={
        "fn_index": search["id"], "session_hash": session_hash,
        "data": [query, profile, "all", remote_only, "", False, ""],
    })
    response.raise_for_status()
    job_id = response.json()["event_id"]
    with client.stream("GET", "/app/gradio_api/queue/data", params={"session_hash": session_hash}) as stream:
        stream.raise_for_status()
        for line in stream.iter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line.removeprefix("data: "))
            if event.get("msg") == "process_completed" and event.get("event_id") == job_id:
                assert event["success"] is True, event["output"]
                return event["output"]["data"]
    pytest.fail("Очередь Gradio закрылась до завершения поиска")


def test_snapshot_to_website_to_skill_tip(web_client, bundled_db):
    """Проверить сценарий от снимка до подсказки на сайте."""
    home = web_client.get("/", follow_redirects=False)
    assert home.status_code == 307 and home.headers["location"] == "/app/"
    assert web_client.get("/app/").status_code == 200
    count = len(load_corpus(bundled_db)[0])
    assert count > 0
    assert web_client.get("/health").json() == {"status": "ok", "vacancies": count, "backend": "tfidf"}

    html, header, sources, remote = submit_search_form(
        web_client, query="RL-инженер в команду локомоции", profile="Python, PyTorch, Isaac Lab",
    )
    assert f"Вакансий в базе: {count}" in header
    assert "Вакансии Яндекса" in sources
    assert remote["visible"] is True
    first_card = html.split('<article class="job-card">', 1)[1].split("</article>", 1)[0]
    assert "RL-инженер в команду локомоции" in first_card
    assert "Isaac Lab, PyTorch, Python" in first_card
    assert "Что подтянуть" in first_card and "MuJoCo" in first_card
    assert "https://yandex.ru/jobs/vacancies/" in first_card
    assert "Рейтинг показывает" in html


def signed_init_data(token="test-token", auth_date=1000):
    """Сформировать подписанные данные тестового бота."""
    data = {"auth_date": str(auth_date), "user": json.dumps({"id": 123})}
    check = "\n".join(f"{key}={value}" for key, value in sorted(data.items()))
    key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


def test_telegram_signature_tampering_and_expiration():
    """Проверить валидную, изменённую и просроченную подписи."""
    raw = signed_init_data()
    assert verify_init_data(raw, "test-token", now=1100) == 123
    with pytest.raises(ValueError):
        verify_init_data(raw.replace("auth_date=1000", "auth_date=1001"), "test-token", now=1100)
    with pytest.raises(ValueError):
        verify_init_data(raw, "test-token", now=5000)


def test_bot_start_help_search_prompt_and_group_filter(monkeypatch):
    """Проверить команды бота, кнопку и фильтрацию групп."""
    class EndPolling(Exception):
        """Остановить тестовый цикл получения обновлений."""
        pass

    url = "https://example.com/app/"
    monkeypatch.setattr("vacancy_app.config.settings", replace(
        Settings(), bot_token="fake-bot-token", mini_app_url=url,
    ))
    calls = []
    offsets = []

    def respond(request):
        """Вернуть тестовый ответ Bot API по методу запроса."""
        method = request.url.path.rsplit("/", 1)[-1]
        payload = json.loads(request.content)
        calls.append((method, payload))
        result = True
        if method == "getWebhookInfo":
            result = {"url": ""}
        if method == "getUpdates":
            offsets.append(payload["offset"])
            if len(offsets) == 2:
                raise EndPolling
            result = [
                {"update_id": 21, "message": {"chat": {"type": "private", "id": 12}, "text": "/start"}},
                {"update_id": 22, "message": {"chat": {"type": "private", "id": 12}, "text": "/help"}},
                {"update_id": 23, "message": {"chat": {"type": "private", "id": 12}, "text": "Python и SQL"}},
                {"update_id": 24, "message": {"chat": {"type": "group", "id": 77}, "text": "/start"}},
            ]
        return httpx.Response(200, json={"ok": True, "result": result})

    client_type = httpx.AsyncClient

    def open_test_client(**kwargs):
        """Создать HTTP-клиент с тестовым транспортом."""
        return client_type(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", open_test_client)
    with pytest.raises(EndPolling):
        run_path(str(ROOT / "bot.py"), run_name="__main__")

    first_menu = next(payload for method, payload in calls if method == "setChatMenuButton")
    assert first_menu["menu_button"]["web_app"]["url"] == url
    replies = [payload for method, payload in calls if method == "sendMessage"]
    assert len(replies) == 3
    assert all(reply["chat_id"] == 12 for reply in replies)
    assert "Привет" in replies[0]["text"]
    assert "/start" in replies[1]["text"]
    assert "Открыть анализатор" in replies[2]["text"]
    assert all(reply["reply_markup"]["inline_keyboard"][0][0]["web_app"]["url"] == url for reply in replies)
    assert offsets == [0, 25]
