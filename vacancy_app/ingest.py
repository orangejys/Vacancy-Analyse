"""Очистка и нормализация данных источника «Работа России»."""

import re
from html.parser import HTMLParser
from urllib.parse import urlparse


class TextExtractor(HTMLParser):
    """Собрать видимый текст из HTML."""
    def __init__(self):
        """Подготовить буфер текста и состояние парсера."""
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        """Учесть открытие тега и начало скрытого блока."""
        if tag in {"script", "style"}:
            self.skip += 1
        if tag in {"p", "li", "br", "div", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        """Учесть закрытие тега или окончание скрытого блока."""
        if tag in {"script", "style"}:
            self.skip = max(0, self.skip - 1)
        if tag in {"p", "li", "div"}:
            self.parts.append("\n")

    def handle_data(self, data):
        """Сохранить видимый текстовый фрагмент."""
        if not self.skip:
            self.parts.append(data)


def plain_text(html: str) -> str:
    """Преобразовать HTML в строки очищенного текста.

    >>> plain_text('<p>Python &amp; SQL</p>')
    'Python & SQL'
    """
    parser = TextExtractor()
    parser.feed(html)
    return "\n".join(" ".join(line.split()) for line in "".join(parser.parts).splitlines() if line.strip())


def safe_url(url: str) -> str:
    """Вернуть допустимый HTTPS-адрес или вызвать ValueError.

    >>> safe_url('https://hh.ru/vacancy/123')
    'https://hh.ru/vacancy/123'
    >>> safe_url('http://hh.ru/vacancy/123')
    Traceback (most recent call last):
    ...
    ValueError: Ссылка вакансии должна быть обычным HTTPS URL
    """
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Ссылка вакансии должна быть обычным HTTPS URL")
    return url


SOURCE_NAME = "Работа России"
API_URL = "https://opendata.trudvsem.ru/api/v1/vacancies"
DEFAULT_QUERIES = [
    "программист", "Python", "аналитик данных", "DevOps", "тестировщик",
    "системный аналитик", "системный администратор", "backend", "машинное обучение",
    "разработчик", "инженер-программист", "Java", "frontend", "Linux", "аналитик 1С",
    "информационная безопасность", "автоматизация тестирования",
    "инженер данных", "прикладной программист", "веб разработчик", "разработчик C++",
    "разработчик C#", "разработчик 1С", "разработчик JavaScript", "системный архитектор",
    "сопровождение программного обеспечения", "программист БД", "fullstack", "data scientist",
    "data engineer", "QA инженер", "специалист технической поддержки", "администратор баз данных",
]
RU_IT_TITLE = re.compile(
    r"программист|разработчик|тестировщик|аналитик.*данн|системн.*аналитик|"
    r"бизнес.*аналитик|системн.*администратор|инженер.*(?:программ|тестир)|"
    r"машинн.*обучен|информационн.*безопасност|защит.*информаци|инженер.*данных|data (?:analyst|engineer|scientist)|"
    r"техническ.*поддержк|администратор.*баз.*данных|системн.*архитектор|системн.*инженер|сетев.*инженер|"
    r"инфокоммуникационн.*технолог|информационн.*технолог|безопасн.*разработк|\b(?:it|ит)[ -](?:специалист|инженер|архитектор)"
    r"|архитектор\s+(?:it|ит)\b|(?:внедрен|сопровождени).*программн.*обеспечени|"
    r"devops|backend|frontend|full.?stack|software|developer|python|java|\b(?:ml|qa)\b", re.IGNORECASE,
)


def normalize_trudvsem(payload: dict, fetched_at: str) -> list[dict]:
    """Преобразовать российские IT-вакансии API в записи базы."""
    from .policy import is_russian_record
    from .skills import detect_level
    if str(payload.get("status")) != "200":
        raise ValueError("Работа России: API вернул ошибку")
    jobs = {}
    for wrapper in payload["results"]["vacancies"]:
        row = wrapper["vacancy"]
        region = row.get("region") or {}
        code = str(region.get("region_code", ""))
        name = region.get("name", "").strip()
        if not name or not is_russian_record({"country_code": "RU", "region_code": code}):
            continue
        foreign = (row.get("workPlaceType") or {}).get("workPlaceForeign", False)
        if foreign is True or str(foreign).lower() in {"true", "1"}:
            continue
        title = plain_text(row.get("job-name", ""))
        if not RU_IT_TITLE.search(title):
            continue
        url = safe_url(row["vac_url"])
        if urlparse(url).hostname not in {"trudvsem.ru", "www.trudvsem.ru"}:
            continue
        addresses = (row.get("addresses") or {}).get("address", [])
        if isinstance(addresses, dict):
            addresses = [addresses]
        locations = [address.get("location", "") for address in addresses if isinstance(address, dict)]
        city_match = re.search(r"(?:\bг\.?\s+|город\s+)([^,]+)", ", ".join(locations), re.IGNORECASE)
        city = city_match.group(1).strip() if city_match else ""
        location = f"Россия, {name}" + (f", {city}" if city and city.casefold() not in name.casefold() else "")
        content = []
        for field, label in [("duty", "Обязанности"), ("requirements", "Требования"), ("qualification", "Квалификация")]:
            value = plain_text(str(row.get(field) or ""))
            if value:
                content.append(f"{label}: {value}")
        requirement = row.get("requirement") or {}
        if requirement.get("experience") is not None:
            content.append(f"Опыт работы (лет): {requirement['experience']}")
        for field, label in [("schedule", "График"), ("employment", "Занятость")]:
            if row.get(field):
                content.append(f"{label}: {row[field]}")
        terms = row.get("term") or {}
        if isinstance(terms, dict) and terms.get("text"):
            content.append("Условия: " + plain_text(str(terms["text"])))
        description = "\n".join(content)
        if not description:
            continue
        schedule = str(row.get("schedule") or "")
        # Do not infer remote from an address or a casual mention of home office.
        remote = int(bool(re.search(r"дистанционн|удал[её]н", schedule, re.IGNORECASE)))
        salary = str(row.get("salary") or "Не указана")
        currency = str(row.get("currency") or "").casefold()
        if salary != "Не указана" and ("руб" in currency or currency in {"rub", "rur"}) and "₽" not in salary:
            salary += " ₽"
        company = row.get("company") or {}
        ident = f"trudvsem:{company.get('companycode', '')}:{row['id']}"
        jobs[ident] = dict(
            id=ident, source=SOURCE_NAME, url=url, title=title,
            company=company.get("name") or "Работодатель не указан", location=location,
            country_code="RU", region_code=code, salary=salary,
            description=description, level=detect_level(title), remote=remote,
            posted_at=str(row.get("creation-date") or ""), fetched_at=fetched_at, active=1,
        )
    return list(jobs.values())
