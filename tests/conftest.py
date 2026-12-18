"""Общие фикстуры базы и запрет живых HTTP-вызовов."""

import pytest

from vacancy_app.db import replace_source


@pytest.fixture
def make_job():
    """Предоставить фабрику записей вакансий для тестов."""
    def create(job_id, title, description, *, remote=1, level="junior", location="Россия, Москва"):
        """Создать тестовую запись с заданными полями."""
        return {
            "id": job_id,
            "source": "Fixture",
            "url": f"https://example.com/{job_id}",
            "title": title,
            "company": "Test",
            "location": location,
            "country_code": "RU",
            "region_code": "7700000000000",
            "salary": "Не указана",
            "description": description,
            "level": level,
            "remote": remote,
            "posted_at": "2026-12-16",
            "fetched_at": "2026-12-16T00:00:00+00:00",
            "active": 1,
        }

    return create


@pytest.fixture
def db(tmp_path, make_job):
    """Развернуть временную базу с двумя вакансиями."""
    path = tmp_path / "vacancies.db"
    replace_source(path, "Fixture", [
        make_job("py", "Junior Python Backend Developer", "Python FastAPI SQL Docker " * 100),
        make_job(
            "js", "Senior JavaScript Frontend Developer", "JavaScript React TypeScript browser",
            level="senior", remote=0, location="Россия, Казань",
        ),
    ], "2026-12-16T00:00:00+00:00")
    return path


@pytest.fixture(autouse=True)
def block_live_http(monkeypatch):
    """Запретить сетевые запросы тестов через HTTPX."""
    import httpx

    def reject_request(transport, request):
        """Остановить тест при попытке сетевого обращения."""
        pytest.fail(f"Тест попытался обратиться к сети: {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject_request)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject_request)


@pytest.fixture(scope="session")
def bundled_db(tmp_path_factory):
    """Восстановить настоящий снимок штатной CLI-командой во временный файл."""
    import os
    import subprocess
    import sys

    from vacancy_app.config import ROOT

    db_path = tmp_path_factory.mktemp("bundled-snapshot") / "vacancies.db"
    snapshot = ROOT / "data" / "russian_it_snapshot.json.gz"
    subprocess.run(
        [sys.executable, "-m", "scripts.import_jobs", "--snapshot", str(snapshot)],
        cwd=ROOT, env={**os.environ, "DB_PATH": str(db_path)}, check=True, timeout=60,
    )
    return db_path
