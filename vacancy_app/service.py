from dataclasses import dataclass

import httpx

from . import rag
from .policy import HH_SOURCE
from .retrieval import Hit, Retriever


@dataclass
class SearchResult:
    hits: list[Hit]
    summary: str
    ai: dict | None = None
    notice: str = ""


class VacancyService:
    def __init__(self, settings):
        self.settings = settings
        self.retriever = Retriever(settings.db_path, settings.backend, settings.embedding_model)

    def search(self, query, profile="", level="all", remote_only=False, location="", use_llm=False):
        hits = self.retriever.search(query, profile, level, remote_only, location)
        if not hits:
            return SearchResult([], "В этой базе подходящих вакансий не найдено. Попробуй изменить запрос или фильтры.")
        ranked = bool((query or "").strip() or (profile or "").strip())
        summary = (f"Показано по запросу: {len(hits)}." if ranked else f"Из последних публикаций: {len(hits)}.")
        result = SearchResult(hits, summary)
        if use_llm and not ranked:
            result.notice = "Для AI-объяснения введи запрос или укажи свои навыки."
        if use_llm and ranked:
            try:
                result.ai = rag.explain(query, profile, hits, self.settings.openrouter_key,
                    self.settings.llm_model, {"level": level, "remote_only": remote_only, "location": location})
                result.summary = result.ai["summary"]
                if any(hit.job["source"] == HH_SOURCE for hit in hits):
                    result.notice = "Карточки hh.ru остались в подборке. OpenRouter пояснил вакансии из других источников."
            except rag.ExplanationError as exc:
                result.notice = f"{exc} Показаны результаты поиска по базе."
            except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
                # Do not log request URLs, headers, raw provider errors or personal prompts.
                result.notice = "AI-объяснение недоступно. Показаны результаты поиска по базе."
        return result
