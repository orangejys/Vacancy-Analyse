"""Обновление российских IT-вакансий по API и RSS или импорт готового снимка."""
import argparse
import json
from sqlite3 import DatabaseError
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from xml.etree.ElementTree import ParseError

import httpx

from vacancy_app.config import settings
from vacancy_app.db import VACANCY_COLUMNS, connect, init_db, replace_source, sync_timestamp
from vacancy_app.habr_feed import RSS_URL, SOURCE_NAME as HABR_NAME, normalize_habr
from vacancy_app.ingest import API_URL, DEFAULT_QUERIES, SOURCE_NAME, normalize_trudvsem, safe_url
from vacancy_app.policy import HH_SOURCE, is_russian_record

SOURCES = {
    SOURCE_NAME: {"trudvsem.ru", "www.trudvsem.ru"},
    HABR_NAME: {"career.habr.com"},
    "Вакансии Яндекса": {"yandex.ru"},
    HH_SOURCE: {"hh.ru", "www.hh.ru"},
}
ONLINE = {"trudvsem": SOURCE_NAME, "habr": HABR_NAME}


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


def fetch_jobs(queries: list[str], fetched_at: str, pages: int = 3, days: int = 60) -> list[dict]:
    modified_from = datetime.fromisoformat(fetched_at) - timedelta(days=days)
    updated_since = modified_from.strftime("%Y-%m-%dT%H:%M:%SZ")
    earliest_posted = updated_since[:10]

    def fetch_query(query: str) -> dict:
        accepted = {}
        for page in range(pages):
            response = client.get(API_URL, params={
                "text": query, "limit": 100, "offset": page, "modifiedFrom": updated_since,
            })
            response.raise_for_status()
            payload = response.json()
            for job in normalize_trudvsem(payload, fetched_at):
                if job["posted_at"][:10] >= earliest_posted:
                    accepted[job["id"]] = job
            if len(payload["results"]["vacancies"]) < 100:
                break
        print(f"{query} · принято {len(accepted)}")
        return accepted

    merged = {}
    with httpx.Client(timeout=25, headers={"User-Agent": "ITVacancyAnalyzer-Educational/0.3"}) as client:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for accepted in pool.map(fetch_query, queries):
                merged.update(accepted)
    return list(merged.values())


def fetch_habr(fetched_at: str) -> list[dict]:
    response = httpx.get(RSS_URL, timeout=25, follow_redirects=True)
    response.raise_for_status()
    return normalize_habr(response.content, fetched_at)


def save_batch(batch: dict, allow_older: bool = False):
    source, stamp = batch["source"], batch["fetched_at"]
    saved = replace_source(
        settings.db_path, source, batch["jobs"], stamp, reject_older=not allow_older,
    )
    if saved is False:
        print(f"{source} · уже есть снимок с более поздней датой")
    else:
        print(f"{source} · сохранено {len(batch['jobs'])}")


def main():
    parser = argparse.ArgumentParser(description="Обновление базы российских IT-вакансий")
    parser.add_argument("--source", choices=[*ONLINE, "all"], default="trudvsem")
    parser.add_argument("--snapshot", type=Path, help="Импортировать готовый JSON без сети")
    parser.add_argument("--query", action="append", help="Запрос для «Работы России»; можно повторить")
    parser.add_argument("--pages", type=int, choices=range(1, 6), default=3, metavar="1–5")
    parser.add_argument("--days", type=int, choices=range(1, 366), default=60, metavar="1–365")
    parser.add_argument("--force", action="store_true", help="Пропустить шестичасовой интервал или восстановить старый JSON")
    args = parser.parse_args()
    errors = (httpx.HTTPError, ParseError, DatabaseError, ValueError, KeyError, TypeError, OSError)
    init_db(settings.db_path)
    if args.snapshot:
        try:
            snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
            for batch in validate_snapshot(snapshot):
                save_batch(batch, allow_older=args.force)
        except errors as exc:
            raise SystemExit(f"Импорт снимка остановлен: {exc}") from None
        return

    now = datetime.now(timezone.utc)
    stamp = now.isoformat()
    chosen = ONLINE if args.source == "all" else (args.source,)
    failed = []
    for key in chosen:
        source = ONLINE[key]
        try:
            with connect(settings.db_path) as con:
                last = con.execute("SELECT synced_at FROM sync_log WHERE source=?", (source,)).fetchone()
            if last and not args.force:
                if now - sync_timestamp(last["synced_at"]) < timedelta(hours=6):
                    print(f"{source} · снимок обновлялся менее 6 часов назад")
                    continue
            if key == "trudvsem":
                jobs = fetch_jobs(args.query or DEFAULT_QUERIES, stamp, args.pages, args.days)
            else:
                jobs = fetch_habr(stamp)
            save_batch({"source": source, "fetched_at": stamp, "jobs": jobs})
        except errors as exc:
            failed.append(source)
            print(f"{source} · обновление не выполнено, сохранён предыдущий снимок ({exc})")
    if failed:
        raise SystemExit("Не удалось обновить: " + ", ".join(failed))


if __name__ == "__main__":
    main()
