import re

HH_SOURCE = "hh.ru"


def is_russian_record(job: dict) -> bool:
    """Country + a region code from the Russian source, never text-language guessing."""
    code = str(job.get("region_code", ""))
    return job.get("country_code") == "RU" and bool(re.fullmatch(r"[0-9]{13}", code)) and not code.startswith("00")
