"""Проверки восстановления и обновления корпуса вакансий."""

import gzip
import json
from dataclasses import replace
from types import SimpleNamespace

import httpx

from scripts import import_jobs
from vacancy_app.config import ROOT, Settings
from vacancy_app.db import load_corpus, replace_source
from vacancy_app.service import VacancyService


def test_bundled_snapshot_can_be_restored_to_a_new_database(bundled_db):
    """Проверить восстановление записей и связей из снимка."""
    with gzip.open(ROOT / "data" / "russian_it_snapshot.json.gz", "rt", encoding="utf-8") as stream:
        batches = import_jobs.validate_snapshot(json.load(stream))
    expected_ids = {row["id"] for batch in batches for row in batch["jobs"] if row["active"]}

    jobs, chunks, sync = load_corpus(bundled_db)

    assert jobs.keys() == expected_ids
    assert {chunk["vacancy_id"] for chunk in chunks} == expected_ids
    assert {row["source"] for row in sync} == {batch["source"] for batch in batches}
    assert all(row["country_code"] == "RU" for row in jobs.values())


def test_failed_online_update_keeps_previous_records(monkeypatch, tmp_path, make_job):
    """Убедиться, что сбой обновления сохраняет предыдущие записи."""
    path = tmp_path / "vacancies.db"
    source = import_jobs.ONLINE["trudvsem"]
    previous = make_job("trudvsem:fixture:1", "Python Developer", "Python SQL") | {"source": source}
    replace_source(path, source, [previous], "2026-12-17T00:00:00+00:00")
    monkeypatch.setattr(import_jobs, "settings", replace(Settings(), db_path=path))

    def fail(queries, fetched_at, pages, days):
        """Имитировать сетевой тайм-аут источника."""
        raise httpx.ReadTimeout("API unavailable")

    monkeypatch.setattr(import_jobs, "fetch_jobs", fail)
    assert import_jobs.refresh_sources(["trudvsem"], SimpleNamespace(query=None, pages=1, days=1), force=True) == [source]
    jobs, _, sync = load_corpus(path)
    assert set(jobs) == {"trudvsem:fixture:1"}
    assert sync[0]["synced_at"] == "2026-12-17T00:00:00+00:00"


def test_service_reloads_index_after_import_without_recreation(tmp_path, make_job):
    """Проверить обновление индекса после изменения базы."""
    path = tmp_path / "vacancies.db"
    service = VacancyService(replace(Settings(), db_path=path, backend="tfidf"))
    initial = service.retriever
    assert service.search("Python").hits == []

    vacancy = make_job("new", "Junior Python Developer", "Требования: Python, SQL, Git")
    replace_source(path, "Fixture", [vacancy], "2026-12-18T00:00:00+00:00")

    assert [hit.job["id"] for hit in service.search("Python").hits] == ["new"]
    assert service.retriever is not initial
