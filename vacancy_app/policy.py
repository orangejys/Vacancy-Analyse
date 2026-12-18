"""Проверка российского региона и идентификаторов источников."""

import re

HH_SOURCE = "hh.ru"


def is_russian_record(job: dict) -> bool:
    """Country + a region code from the Russian source, never text-language guessing."""
    code = str(job.get("region_code", ""))
    if job.get("country_code") != "RU":
        return False
    if job.get("source") == HH_SOURCE and re.fullmatch(r"hh:[1-9][0-9]*", code):
        return True
    return bool(re.fullmatch(r"[0-9]{13}", code)) and not code.startswith("00")
