"""Import vacancies using the official HeadHunter search and area directory."""

from datetime import datetime, timedelta

import httpx

from .ingest import plain_text
from .policy import HH_SOURCE
from .skills import detect_level

API_URL = "https://api.hh.ru"
RUSSIA_AREA = "113"
IT_CATEGORY = "11"
PAGE_SIZE = 100
MAX_PAGES = 20


def russian_areas(tree: dict) -> dict[str, str]:
    if tree["id"] != RUSSIA_AREA:
        raise ValueError("hh.ru: ожидался справочник регионов России")
    names = {}
    pending = [tree]
    while pending:
        area = pending.pop()
        names[area["id"]] = area["name"]
        pending.extend(area["areas"])
    return names


def salary_text(salary: dict) -> str:
    lower, upper = salary.get("from"), salary.get("to")
    if lower is not None and upper is not None:
        amount = f"{lower}–{upper}"
    elif lower is not None:
        amount = f"от {lower}"
    elif upper is not None:
        amount = f"до {upper}"
    else:
        return "Не указана"
    currency = salary.get("currency") or ""
    return f"{amount} {'₽' if currency in ('RUR', 'RUB') else currency}".strip()


def normalize_vacancy(item: dict, areas: dict[str, str], fetched_at: str) -> dict | None:
    area_id = (item.get("area") or {}).get("id")
    vacancy_id = str(item["id"])
    title = item["name"].strip()
    if area_id not in areas or item.get("archived") or not title:
        return None
    if not vacancy_id.isascii() or not vacancy_id.isdecimal():
        return None

    snippet = item.get("snippet") or {}
    excerpts = []
    for field, label in (("requirement", "Фрагмент требований"), ("responsibility", "Фрагмент обязанностей")):
        text = plain_text(snippet.get(field) or "")
        if text:
            excerpts.append(f"{label}: {text}")

    remote = any(work_format["id"] == "REMOTE" for work_format in (item.get("work_format") or []))
    remote = remote or (item.get("schedule") or {}).get("id") == "remote"
    location = "Россия" if area_id == RUSSIA_AREA else f"Россия, {areas[area_id]}"
    return dict(
        id=f"hh:{vacancy_id}", source=HH_SOURCE, url=f"https://hh.ru/vacancy/{vacancy_id}",
        title=title, company=(item.get("employer") or {}).get("name") or "Работодатель не указан",
        location=location, country_code="RU", region_code=f"hh:{area_id}",
        salary=salary_text(item.get("salary_range") or item.get("salary") or {}),
        description="\n".join(excerpts) or title, level=detect_level(title), remote=int(remote),
        posted_at=item.get("published_at") or "", fetched_at=fetched_at, active=1,
    )


def fetch_vacancies(client: httpx.Client, fetched_at: str, days: int) -> list[dict]:
    def get(path: str, params: dict | None = None) -> dict:
        response = client.get(path, params=params)
        response.raise_for_status()
        return response.json()

    catalog = get("/professional_roles")
    roles = next((category["roles"] for category in catalog["categories"] if category["id"] == IT_CATEGORY), [])
    if not roles:
        raise ValueError("hh.ru: категория ИТ отсутствует в справочнике")
    areas = russian_areas(get(f"/areas/{RUSSIA_AREA}"))
    end = datetime.fromisoformat(fetched_at)
    start = end - timedelta(days=days)
    jobs = {}
    for role in roles:
        params = {
            "area": RUSSIA_AREA, "professional_role": role["id"], "per_page": PAGE_SIZE,
            "date_from": start.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "date_to": end.strftime("%Y-%m-%dT%H:%M:%S%z"), "order_by": "publication_time",
        }
        for page in range(MAX_PAGES):
            payload = get("/vacancies", {**params, "page": page})
            for item in payload["items"]:
                job = normalize_vacancy(item, areas, fetched_at)
                if job:
                    jobs[job["id"]] = job
            if page + 1 >= payload["pages"] or not payload["items"]:
                break
    return list(jobs.values())
