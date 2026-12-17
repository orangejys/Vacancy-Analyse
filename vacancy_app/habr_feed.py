import re
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from xml.etree import ElementTree

from .ingest import plain_text
from .skills import detect_level

SOURCE_NAME = "Хабр Карьера"
RSS_URL = "https://career.habr.com/vacancies/rss"
REGIONS = {
    "Москва": "7700000000000", "Санкт-Петербург": "7800000000000",
    "Казань": "1600000000000", "Нижний Новгород": "5200000000000",
    "Екатеринбург": "6600000000000", "Новосибирск": "5400000000000",
    "Ростов-на-Дону": "6100000000000", "Самара": "6300000000000",
    "Уфа": "0200000000000", "Краснодар": "2300000000000",
    "Воронеж": "3600000000000", "Томск": "7000000000000",
    "Пермь": "5900000000000", "Владивосток": "2500000000000",
    "Тюмень": "7200000000000", "Омск": "5500000000000",
    "Челябинск": "7400000000000", "Красноярск": "2400000000000",
    "Вологда": "3500000000000", "Ижевск": "1800000000000",
    "Ярославль": "7600000000000", "Рязань": "6200000000000",
    "Тверь": "6900000000000", "Тула": "7100000000000",
    "Волгоград": "3400000000000", "Саратов": "6400000000000",
    "Калининград": "3900000000000", "Набережные Челны": "1600000000000",
    "Дубна": "5000000000000", "Мурманск": "5100000000000", "Хабаровск": "2700000000000",
    "Иннополис": "1600000000000", "Белгород": "3100000000000",
}
LEVELS = {"intern": "junior", "junior": "junior", "middle": "middle", "senior": "senior", "lead": "senior"}
CITY = re.compile(r"([^,()]+) \(Россия\)")
SALARY = re.compile(r"\b(?:от [\d ]+ ₽(?: до [\d ]+ ₽)?|до [\d ]+ ₽)", re.IGNORECASE)
TECH_ROLE = re.compile(
    r"разработ|программист|инженер|тестиров|"
    r"аналитик|архитектор|администратор|специалист.{0,30}(?:it|ит|безопасност)|"
    r"developer|engineer|\b(?:qa|sre|devops|frontend|backend|fullstack|analyst|ml|data)\b",
    re.IGNORECASE,
)


def normalize_habr(content: bytes, fetched_at: str) -> list[dict]:
    root = ElementTree.fromstring(content)
    if root.tag != "rss" or root.find("channel") is None:
        raise ValueError("Хабр Карьера: ожидался RSS-канал вакансий")
    jobs = {}
    for item in root.findall("./channel/item"):
        title_match = re.search(r"«([^»]+)»", item.findtext("title", ""))
        if not title_match or not TECH_ROLE.search(title_match[1]):
            continue
        description = plain_text(item.findtext("description", ""))
        body = description.split("».", 1)[-1].strip()
        location, _, rest = body.partition(". ")
        places = [CITY.fullmatch(part.strip()) for part in location.split(",")]
        if not rest or not all(places):
            continue
        cities = [place[1] for place in places]
        if not all(city in REGIONS for city in cities):
            continue
        link = urlparse(item.findtext("link", ""))
        if link.netloc != "career.habr.com" or link.scheme != "https" or not re.fullmatch(r"/vacancies/\d+", link.path):
            continue
        metadata, _, raw_tags = rest.partition("Требуемые навыки:")
        tags = re.findall(r"#([^,\s]+)", raw_tags.rstrip(". "))
        title = title_match[1]
        level = next((LEVELS[tag.lower()] for tag in tags if tag.lower() in LEVELS), detect_level(title))
        skills = [tag for tag in tags if tag.lower() not in LEVELS]
        salary = SALARY.search(metadata)
        remote = int("Можно удалённо" in metadata or "Можно удаленно" in metadata)
        try:
            posted_at = parsedate_to_datetime(item.findtext("pubDate", "")).date().isoformat()
        except (TypeError, ValueError):
            continue
        ident = "habr:" + link.path.rsplit("/", 1)[-1]
        jobs[ident] = dict(
            id=ident, source=SOURCE_NAME, url=f"https://career.habr.com{link.path}",
            title=title, company=item.findtext("author") or "Работодатель не указан",
            location="Россия, " + ", ".join(cities), country_code="RU", region_code=REGIONS[cities[0]],
            salary=salary[0] if salary else "Не указана", description="Требования: " + ", ".join(skills) if skills else title,
            level=level, remote=remote, posted_at=posted_at, fetched_at=fetched_at, active=1,
        )
    return list(jobs.values())
