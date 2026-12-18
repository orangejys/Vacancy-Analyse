"""Обновление российских IT-вакансий по API и RSS или импорт готового снимка."""
import argparse
import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import DatabaseError
from time import sleep
from urllib.parse import urlparse
from xml.etree.ElementTree import ParseError

import httpx

from vacancy_app.config import MOSCOW_TIMEZONE, settings
from vacancy_app.db import (
    VACANCY_COLUMNS,
    connect,
    init_db,
    replace_source,
    sync_timestamp,
)
from vacancy_app.habr_feed import RSS_URL, normalize_habr
from vacancy_app.habr_feed import SOURCE_NAME as HABR_NAME
from vacancy_app.hh_api import API_URL as HH_API_URL
from vacancy_app.hh_api import fetch_vacancies as fetch_hh_vacancies
from vacancy_app.ingest import (
    API_URL,
    DEFAULT_QUERIES,
    SOURCE_NAME,
    normalize_trudvsem,
    safe_url,
)
from vacancy_app.policy import HH_SOURCE, is_russian_record

SOURCES = {
    SOURCE_NAME: {"trudvsem.ru", "www.trudvsem.ru"},
    HABR_NAME: {"career.habr.com"},
    "Вакансии Яндекса": {"yandex.ru"},
    HH_SOURCE: {"hh.ru", "www.hh.ru"},
}
ONLINE = {"trudvsem": SOURCE_NAME, "habr": HABR_NAME, "hh": HH_SOURCE}
WATCH_INTERVAL = 30 * 60
IMPORT_ERRORS = (httpx.HTTPError, ParseError, DatabaseError, ValueError, KeyError, TypeError, OSError, EOFError)


def validate_snapshot(snapshot: dict) -> list[dict]:
    if snapshot.get("schema_version") != 2 or snapshot.get("scope") != "RU":
        raise ValueError("Нужен российский снимок версии 2")
    batches = snapshot.get("sources")
    if not isinstance(batches, list) or not batches:
        raise ValueError("В снимке нет источников")
    seen_sources = set()
    seen_jobs = set()
    for batch in batches:
        source = batch["source"]
        if source not in SOURCES or source in seen_sources or not batch.get("jobs"):
            raise ValueError("Неизвестный, повторяющийся или пустой источник")
        seen_sources.add(source)
        datetime.fromisoformat(batch["fetched_at"])
        for job in batch["jobs"]:
            if set(job) != set(VACANCY_COLUMNS) or job["remote"] not in (0, 1) or job["active"] not in (0, 1):
                raise ValueError("Некорректные поля вакансии в снимке")
            if job.get("source") != source or not is_russian_record(job):
                raise ValueError("Снимок содержит запись без российского региона")
            url = urlparse(safe_url(job["url"]))
            if url.hostname not in SOURCES[source]:
                raise ValueError("Ссылка ведёт на другой источник")
            if source == HH_SOURCE:
                vacancy_id = url.path.removeprefix("/vacancy/")
                if not url.path.startswith("/vacancy/") or not vacancy_id.isascii() or not vacancy_id.isdigit():
                    raise ValueError("Для hh.ru нужна ссылка на конкретную вакансию")
                if job["id"] != f"hh:{vacancy_id}":
                    raise ValueError("ID записи hh.ru должен совпадать с ID в ссылке")
            if job["id"] in seen_jobs:
                raise ValueError("Повторяющийся ID в снимке")
            seen_jobs.add(job["id"])
    return batches


def fetch_jobs(queries: list[str] | None, fetched_at: str, pages: int = 60, days: int = 365) -> list[dict]:
    modified_from = datetime.fromisoformat(fetched_at) - timedelta(days=days)
    updated_since = modified_from.strftime("%Y-%m-%dT%H:%M:%SZ")
    earliest_posted = updated_since[:10]
    searches = [(query, {"text": query}) for query in queries or DEFAULT_QUERIES]
    if not queries:
        searches.insert(0, ("Сфера информационных технологий", {"industry": "InformationTechnology"}))

    def get_page(params: dict):
        for attempt in range(3):
            try:
                response = client.get(API_URL, params=params)
                response.raise_for_status()
                return response.json()
            except (httpx.TimeoutException, httpx.NetworkError):
                if attempt == 2:
                    raise
                sleep(2 ** attempt)

    def fetch_query(search: tuple[str, dict]) -> dict:
        label, filters = search
        accepted = {}
        for page in range(pages):
            payload = get_page({
                **filters, "limit": 100, "offset": page, "modifiedFrom": updated_since,
            })
            for job in normalize_trudvsem(payload, fetched_at):
                if job["posted_at"][:10] >= earliest_posted:
                    accepted[job["id"]] = job
            if len(payload["results"]["vacancies"]) < 100:
                break
        print(f"{label} · принято {len(accepted)}")
        return accepted

    merged = {}
    with httpx.Client(timeout=25, headers={"User-Agent": "ITVacancyAnalyzer-Educational/0.4"}) as client:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for accepted in pool.map(fetch_query, searches):
                merged.update(accepted)
    return list(merged.values())


def fetch_habr(fetched_at: str) -> list[dict]:
    response = httpx.get(RSS_URL, timeout=25, follow_redirects=True)
    response.raise_for_status()
    return normalize_habr(response.content, fetched_at)


def fetch_hh(fetched_at: str, days: int) -> list[dict]:
    if not settings.hh_access_token:
        raise ValueError("укажи токен приложения hh.ru в HH_ACCESS_TOKEN")
    headers = {
        "User-Agent": "ITVacancyAnalyzer-Educational/0.4",
        "Authorization": f"Bearer {settings.hh_access_token}",
    }
    try:
        with httpx.Client(base_url=HH_API_URL, timeout=25, headers=headers) as client:
            return fetch_hh_vacancies(client, fetched_at, days)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            raise ValueError("API hh.ru отклонил доступ, проверь токен приложения и его разрешения") from None
        raise


def save_batch(batch: dict, allow_older: bool = False):
    source, stamp = batch["source"], batch["fetched_at"]
    saved = replace_source(
        settings.db_path, source, batch["jobs"], stamp, reject_older=not allow_older,
    )
    if saved is False:
        print(f"{source} · уже есть снимок с более поздней датой")
    else:
        print(f"{source} · сохранено {len(batch['jobs'])}")


def refresh_sources(chosen, args, *, force=False) -> list[str]:
    failed = []
    for key in chosen:
        source = ONLINE[key]
        now = datetime.now(UTC)
        stamp = now.isoformat()
        try:
            with connect(settings.db_path) as con:
                last = con.execute("SELECT synced_at FROM sync_log WHERE source=?", (source,)).fetchone()
            if last and not force:
                sync_day = sync_timestamp(last["synced_at"]).astimezone(MOSCOW_TIMEZONE).date()
                if sync_day == now.astimezone(MOSCOW_TIMEZONE).date():
                    print(f"{source} · база уже обновлялась сегодня")
                    continue
            if key == "trudvsem":
                jobs = fetch_jobs(args.query, stamp, args.pages, args.days)
            elif key == "hh":
                jobs = fetch_hh(stamp, args.days)
            else:
                jobs = fetch_habr(stamp)
            save_batch({"source": source, "fetched_at": stamp, "jobs": jobs})
        except IMPORT_ERRORS as exc:
            failed.append(source)
            print(f"{source} · обновление не выполнено, сохранён предыдущий снимок ({exc})")
    return failed


def main():
    parser = argparse.ArgumentParser(description="Обновление базы российских IT-вакансий")
    parser.add_argument("--source", choices=[*ONLINE, "all"], help="По умолчанию trudvsem, в режиме --watch — all")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--snapshot", type=Path, help="Импортировать готовый JSON или JSON.GZ без сети")
    mode.add_argument("--watch", action="store_true", help="Проверять дату обновления каждые 30 минут")
    parser.add_argument("--query", action="append", help="Запрос для «Работы России», можно повторить")
    parser.add_argument("--pages", type=int, choices=range(1, 101), default=60, metavar="1–100",
                        help="Страниц на запрос к «Работе России» (по умолчанию 60)")
    parser.add_argument("--days", type=int, choices=range(1, 366), default=365, metavar="1–365",
                        help="Глубина поиска для «Работы России» и hh.ru (по умолчанию 365 дней)")
    parser.add_argument("--force", action="store_true", help="Обновить сразу или восстановить старый снимок")
    args = parser.parse_args()
    init_db(settings.db_path)
    if args.snapshot:
        opener = gzip.open if args.snapshot.suffix == ".gz" else open
        try:
            with opener(args.snapshot, "rt", encoding="utf-8") as stream:
                snapshot = json.load(stream)
            for batch in validate_snapshot(snapshot):
                save_batch(batch, allow_older=args.force)
        except IMPORT_ERRORS as exc:
            raise SystemExit(f"Импорт снимка остановлен: {exc}") from None
        return

    source = args.source or ("all" if args.watch else "trudvsem")
    if source == "all":
        chosen = [key for key in ONLINE if key != "hh" or settings.hh_access_token]
        if not settings.hh_access_token:
            print("hh.ru · для обновления через API нужен HH_ACCESS_TOKEN")
    else:
        chosen = [source]
    if args.watch:
        print("Автообновление запущено. Остановка через Ctrl+C.")
        try:
            force = args.force
            while True:
                refresh_sources(chosen, args, force=force)
                force = False
                sleep(WATCH_INTERVAL)
        except KeyboardInterrupt:
            print("Автообновление остановлено.")
        return

    failed = refresh_sources(chosen, args, force=args.force)
    if failed:
        raise SystemExit("Не удалось обновить: " + ", ".join(failed))


if __name__ == "__main__":
    main()
