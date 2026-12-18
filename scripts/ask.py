"""Выполнить поиск вакансий из командной строки."""

import argparse

from vacancy_app.config import settings
from vacancy_app.service import VacancyService

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Проверка поиска и RAG без интерфейса")
    parser.add_argument("query", nargs="?", default="")
    parser.add_argument("--profile", default="")
    parser.add_argument("--level", choices=["all", "junior", "middle", "senior", "unknown"], default="all")
    parser.add_argument("--remote", action="store_true")
    parser.add_argument("--location", default="")
    parser.add_argument("--llm", action="store_true", help="Отправить запрос, профиль и фрагменты в OpenRouter")
    args = parser.parse_args()
    result = VacancyService(settings).search(args.query, args.profile, args.level, args.remote, args.location, args.llm)
    print(result.summary)
    if result.notice:
        print(result.notice)
    for hit in result.hits:
        score = f"{hit.score:.3f} | " if hit.score > 0 else ""
        job = hit.job
        print(f"\n{score}{job['title']} | {job['location']}")
        print(f"{job['source']}: {job['url']}")
        if hit.skills_to_learn:
            print("Что подтянуть:", ", ".join(hit.skills_to_learn))
    if result.ai:
        import json
        print(json.dumps(result.ai, indent=2, ensure_ascii=False))
