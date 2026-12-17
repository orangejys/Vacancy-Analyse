from dataclasses import dataclass

import httpx

from . import rag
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
        result = SearchResult(hits, f"Найдено {len(hits)} вакансий для рассмотрения. Проверь требования и ограничения региона в первоисточнике.")
        if use_llm:
            try:
                result.ai = rag.explain(query, profile, hits, self.settings.openrouter_key,
                    self.settings.llm_model, {"level": level, "remote_only": remote_only, "location": location})
                result.summary = result.ai["summary"]
            except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
                # Do not log request URLs, headers, raw provider errors or personal prompts.
                result.notice = "AI-объяснение недоступно. Показаны результаты поиска по базе."
        return result
