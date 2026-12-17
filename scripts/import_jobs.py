"""python -m scripts.import_jobs | --snapshot data/snapshot.json"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from vacancy_app.config import settings
from vacancy_app.db import connect, init_db, replace_source
from vacancy_app.ingest import API_URL, DEFAULT_QUERIES, SOURCE_NAME, normalize_trudvsem, safe_url
from vacancy_app.policy import is_russian_record


def validate_snapshot(snapshot: dict) -> dict:
    if snapshot.get("schema_version") != 2 or snapshot.get("scope") != "RU":
        raise ValueError("Нужен российский снимок версии 2; старый международный снимок не подходит")
    batches = snapshot.get("sources")
    if not isinstance(batches, list) or len(batches) != 1:
        raise ValueError("Нужен один снимок Работа России")
    batch = batches[0]
    if batch.get("source") != SOURCE_NAME or not batch.get("jobs"):
        raise ValueError("Некорректный источник или пустая база")
    seen = set()
    for job in batch["jobs"]:
        if not is_russian_record(job) or job.get("source") != SOURCE_NAME:
            raise ValueError("Снимок содержит запись без российского региона")
        if urlparse(safe_url(job["url"])).hostname not in {"trudvsem.ru", "www.trudvsem.ru"}:
            raise ValueError("Ссылка ведёт не на источник Работа России")
        if job["id"] in seen:
            raise ValueError("Повторяющийся ID в снимке")
        seen.add(job["id"])
    return batch


def fetch_jobs(queries: list[str], fetched_at: str) -> list[dict]:
    merged = {}
    with httpx.Client(timeout=50, follow_redirects=True, headers={"User-Agent": "ITVacancyAnalyzer-Educational/0.2"}) as client:
        for query in queries:
            response = client.get(API_URL, params={"text": query, "limit": 100, "offset": 0})
            response.raise_for_status()
            jobs = normalize_trudvsem(response.json(), fetched_at)
            merged.update({job["id"]: job for job in jobs})
            print(f"{query}: принято российских IT-вакансий {len(jobs)}")
    return list(merged.values())


def main():
    parser = argparse.ArgumentParser(description="Российские IT-вакансии → SQLite")
    parser.add_argument("--source", choices=["trudvsem", "all"], default="trudvsem")
    parser.add_argument("--snapshot", type=Path, help="Восстановить российский снимок без сети")
    parser.add_argument("--query", action="append", help="Поисковый запрос источнику; можно повторить несколько раз")
    parser.add_argument("--force", action="store_true", help="Обновить раньше обычного интервала 6 часов")
    args = parser.parse_args()
    init_db(settings.db_path)
    try:
        if args.snapshot:
            batch = validate_snapshot(json.loads(args.snapshot.read_text(encoding="utf-8")))
            jobs, stamp = batch["jobs"], batch["fetched_at"]
        else:
            with connect(settings.db_path) as con:
                last = con.execute("SELECT synced_at FROM sync_log WHERE source=?", (SOURCE_NAME,)).fetchone()
            if last and not args.force and (datetime.now(timezone.utc) - datetime.fromisoformat(last[0])).total_seconds() < 21600:
                print("В базе свежий российский снимок. Повторное обновление через 6 часов или с --force.")
                return
            stamp = datetime.now(timezone.utc).isoformat()
            jobs = fetch_jobs(args.query or DEFAULT_QUERIES, stamp)
        # All responses must succeed before the current source is replaced.
        replace_source(settings.db_path, SOURCE_NAME, jobs, stamp)
        print(f"Сохранено российских IT-вакансий: {len(jobs)}. Перезапусти app.py и bot.py.")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError) as exc:
        raise SystemExit(f"Импорт не выполнен ({type(exc).__name__}): {exc}. Предыдущий снимок сохранён.") from None


if __name__ == "__main__":
    main()
