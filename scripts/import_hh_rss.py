import argparse
import re
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from time import sleep
from urllib.parse import urlsplit
from xml.etree import ElementTree

import httpx

from vacancy_app.config import MOSCOW_TIMEZONE, settings
from vacancy_app.db import connect, init_db, replace_source
from vacancy_app.ingest import RU_IT_TITLE, plain_text
from vacancy_app.policy import HH_SOURCE
from vacancy_app.skills import detect_level

RSS_URL = "https://hh.ru/search/vacancy/rss"
QUERIES = (
    "Python", "Java", "разработчик", "тестировщик", "DevOps",
    "аналитик данных", "системный аналитик", "системный администратор",
    "информационная безопасность",
)
FIELDS = re.compile(
    r"(?:^|\s)(Вакансия компании|Компания|Создана|Опубликована|"
    r"Регион|Город|Предполагаемый уровень месячного дохода|Зарплата)\s*:\s*",
    re.IGNORECASE,
)


def read_fields(description):
    fields = {}
    matches = list(FIELDS.finditer(description))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(description)
        fields[match[1].casefold()] = " ".join(description[match.end():end].split())
    return fields


def publication_date(item, fields):
    created = fields.get("создана") or fields.get("опубликована")
    if created:
        match = re.search(r"\d{2}\.\d{2}\.\d{4}", created)
        if match:
            try:
                return datetime.strptime(match[0], "%d.%m.%Y").date()
            except ValueError:
                pass
    try:
        published = parsedate_to_datetime(item.findtext("pubDate", ""))
    except (ValueError, TypeError):
        return None
    if published.tzinfo is None:
        published = published.replace(tzinfo=MOSCOW_TIMEZONE)
    return published.astimezone(MOSCOW_TIMEZONE).date()


def parse_feed(payload, now, cutoff):
    root = ElementTree.fromstring(payload)
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise ValueError("Ответ hh.ru не содержит RSS-ленты")

    for item in channel.findall("item"):
        title = plain_text(item.findtext("title", ""))
        if not RU_IT_TITLE.search(title):
            continue

        link = urlsplit(item.findtext("link", "").strip())
        hostname = link.hostname or ""
        vacancy = re.fullmatch(r"/vacancy/([1-9][0-9]*)/?", link.path)
        if not vacancy or not (hostname == "hh.ru" or hostname.endswith(".hh.ru")):
            continue

        description = plain_text(item.findtext("description", ""))
        fields = read_fields(description)
        published = publication_date(item, fields)
        if published is None or not cutoff <= published <= now.date():
            continue

        region = fields.get("регион") or fields.get("город") or ""
        location = f"Россия, {region}" if region and region.casefold() != "россия" else "Россия"

        yield {
            "id": f"hh:{vacancy[1]}",
            "source": HH_SOURCE,
            "url": f"https://hh.ru/vacancy/{vacancy[1]}",
            "title": title,
            "company": fields.get("вакансия компании") or fields.get("компания")
                       or "Работодатель не указан",
            "location": location,
            "country_code": "RU",
            "region_code": "hh:113",
            "salary": fields.get("предполагаемый уровень месячного дохода")
                      or fields.get("зарплата") or "Не указана",
            "description": description or title,
            "level": detect_level(title),
            "remote": int(bool(re.search(r"удал[её]нн|дистанционн|remote", title, re.IGNORECASE))),
            "posted_at": published.isoformat(),
            "fetched_at": now.isoformat(),
            "active": 1,
        }


def refresh():
    now = datetime.now(MOSCOW_TIMEZONE)
    cutoff = (now - timedelta(days=7)).date()
    found = {}

    with httpx.Client(timeout=20, follow_redirects=True) as client:
        for query in QUERIES:
            try:
                response = client.get(RSS_URL, params={"area": "113", "text": query})
                response.raise_for_status()
                for job in parse_feed(response.content, now, cutoff):
                    found[job["id"]] = job
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                print(f"hh.ru RSS · {query} · HTTP {status}")
                if status in (401, 403, 429):
                    break
            except (httpx.RequestError, ElementTree.ParseError, ValueError) as exc:
                print(f"hh.ru RSS · {query} · {exc}")

    if not found:
        print("Свежих IT-вакансий в RSS не найдено. Обновление пропущено.")
        return

    init_db(settings.db_path)
    with connect(settings.db_path) as db:
        recent = {
            row["id"]: dict(row)
            for row in db.execute(
                "SELECT * FROM vacancies WHERE source=? AND active=1 "
                "AND substr(posted_at, 1, 10) BETWEEN ? AND ?",
                (HH_SOURCE, cutoff.isoformat(), now.date().isoformat()),
            )
        }

    for ident, job in found.items():
        recent.setdefault(ident, job)

    saved = replace_source(
        settings.db_path, HH_SOURCE, list(recent.values()), now.isoformat(),
        reject_older=True,
    )
    if saved:
        print(f"hh.ru RSS · получено {len(found)} · в базе {len(recent)} свежих карточек")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Загрузка свежих IT-вакансий из RSS hh.ru")
    parser.add_argument("--watch", action="store_true", help="Обновлять каждые 30 минут")
    args = parser.parse_args()

    try:
        refresh()
        while args.watch:
            sleep(30 * 60)
            refresh()
    except KeyboardInterrupt:
        print("Обновление остановлено.")