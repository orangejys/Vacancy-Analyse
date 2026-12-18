"""Хранение вакансий, фрагментов и ревизии корпуса в SQLite."""

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .policy import is_russian_record

VACANCY_COLUMNS = (
    "id", "source", "url", "title", "company", "location", "country_code", "region_code",
    "salary", "description", "level", "remote", "posted_at", "fetched_at", "active",
)

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS vacancies (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT NOT NULL,
    country_code TEXT NOT NULL,
    region_code TEXT NOT NULL,
    salary TEXT NOT NULL,
    description TEXT NOT NULL,
    level TEXT NOT NULL,
    remote INTEGER NOT NULL CHECK(remote IN (0, 1)),
    posted_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1))
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    vacancy_id TEXT NOT NULL REFERENCES vacancies(id) ON DELETE CASCADE,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_vacancy ON chunks(vacancy_id);
CREATE TABLE IF NOT EXISTS sync_log (
    source TEXT PRIMARY KEY,
    synced_at TEXT NOT NULL,
    records INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS corpus_revision (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL
);
INSERT OR IGNORE INTO corpus_revision VALUES (1, 0);
"""


@contextmanager
def connect(path: Path):
    """Открыть SQLite, завершить транзакцию и закрыть соединение."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_db(path: Path):
    """Создать схему и обновить структуру старой базы."""
    with connect(path) as con:
        con.executescript(SCHEMA)
        # Older international databases have no country evidence. Do not mark
        # their rows as RU just because the user upgraded the code.
        columns = {row[1] for row in con.execute("PRAGMA table_info(vacancies)")}
        for field in ("country_code", "region_code"):
            if field not in columns:
                con.execute(f"ALTER TABLE vacancies ADD COLUMN {field} TEXT NOT NULL DEFAULT ''")



def sync_timestamp(value: str) -> datetime:
    """Разобрать ISO-дату и считать дату без часового пояса временем UTC.

    >>> sync_timestamp('2026-12-18T12:00:00').isoformat()
    '2026-12-18T12:00:00+00:00'
    """
    stamp = datetime.fromisoformat(value)
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)


def corpus_revision(path: Path) -> int:
    """Вернуть версию корпуса для обновления поискового индекса."""
    with connect(path) as con:
        return con.execute("SELECT version FROM corpus_revision WHERE id=1").fetchone()[0]


def replace_source(
    path: Path, source: str, jobs: list[dict], fetched_at: str, *, reject_older=False, merge_partial=False,
) -> bool:
    """Replace a complete source snapshot or merge the records from a partial fetch."""
    if not jobs:
        raise ValueError(f"{source}: нет IT-вакансий; предыдущая база сохранена")
    if any(not is_russian_record(job) or job.get("source") != source for job in jobs):
        raise ValueError("В базе разрешены только вакансии с подтверждённым российским регионом")
    init_db(path)
    with connect(path) as con:
        con.execute("BEGIN IMMEDIATE")
        if reject_older:
            last = con.execute("SELECT synced_at FROM sync_log WHERE source=?", (source,)).fetchone()
            if last and sync_timestamp(last["synced_at"]) > sync_timestamp(fetched_at):
                return False
        if not merge_partial:
            con.execute("DELETE FROM vacancies WHERE source=?", (source,))
        columns = ",".join(VACANCY_COLUMNS)
        placeholders = ",".join("?" for _ in VACANCY_COLUMNS)
        for job in jobs:
            if merge_partial:
                current = con.execute(
                    "SELECT fetched_at FROM vacancies WHERE id=? AND source=?", (job["id"], source),
                ).fetchone()
                if current and sync_timestamp(current["fetched_at"]) > sync_timestamp(job["fetched_at"]):
                    continue
                con.execute("DELETE FROM vacancies WHERE id=? AND source=?", (job["id"], source))
            con.execute(
                f"INSERT INTO vacancies ({columns}) VALUES ({placeholders})",
                [job[column] for column in VACANCY_COLUMNS],
            )
            prefix = f"{job['title']} | {job['company']} | {job['location']} | {job['level']}\n"
            # Overlapping passages keep a requirement near a passage boundary.
            words = job["description"].split()
            for start in range(0, max(1, len(words)), 128):
                text = prefix + " ".join(words[start:start + 160])
                con.execute("INSERT INTO chunks(vacancy_id,text) VALUES (?,?)", (job["id"], text))
                if start + 160 >= len(words):
                    break
        if merge_partial:
            # Keep the last complete timestamp so the next watch cycle can retry.
            con.execute(
                "UPDATE sync_log SET records=(SELECT count(*) FROM vacancies WHERE source=?) WHERE source=?",
                (source, source),
            )
        else:
            con.execute("INSERT OR REPLACE INTO sync_log VALUES (?,?,?)", (source, fetched_at, len(jobs)))
        # Remove legacy international data only after a valid import succeeds.
        con.execute("DELETE FROM vacancies WHERE country_code != 'RU' OR region_code = ''")
        con.execute("DELETE FROM sync_log WHERE source NOT IN (SELECT DISTINCT source FROM vacancies)")
        con.execute("UPDATE corpus_revision SET version = version + 1 WHERE id=1")
    return True


def load_corpus(path: Path):
    """Загрузить активные вакансии, их фрагменты и сведения об обновлении."""
    init_db(path)
    with connect(path) as con:
        con.execute("BEGIN")
        jobs = {row["id"]: dict(row) for row in con.execute("SELECT * FROM vacancies WHERE active=1 AND country_code='RU' ORDER BY id") if is_russian_record(dict(row))}
        chunks = [dict(row) for row in con.execute(
            "SELECT chunks.* FROM chunks JOIN vacancies ON vacancies.id=chunks.vacancy_id "
            "WHERE vacancies.active=1 AND vacancies.country_code='RU' ORDER BY chunks.id"
        ) if row["vacancy_id"] in jobs]
        current_sources = {job["source"] for job in jobs.values()}
        sync = [dict(row) for row in con.execute("SELECT * FROM sync_log ORDER BY source") if row["source"] in current_sources]
    return jobs, chunks, sync
