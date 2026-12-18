"""Общий сервис подбора вакансий для интерфейса и консоли."""

from dataclasses import dataclass
from threading import Lock

import httpx

from . import rag
from .db import corpus_revision, init_db
from .retrieval import Hit, Retriever


@dataclass
class SearchResult:
    """Карточки, сводка, необязательное объяснение и уведомление."""
    hits: list[Hit]
    summary: str
    ai: dict | None = None
    notice: str = ""


class VacancyService:
    """Координирует обновление индекса, поиск и объяснения."""
    def __init__(self, settings):
        """Подготовить SQLite и загрузить начальный индекс."""
        self.settings = settings
        self._lock = Lock()
        init_db(settings.db_path)
        self._revision = corpus_revision(settings.db_path)
        self._retriever = Retriever(settings.db_path, settings.backend, settings.embedding_model)

    @property
    def retriever(self) -> Retriever:
        """Вернуть индекс и перестроить его при изменении ревизии базы."""
        with self._lock:
            cfg = self.settings
            revision = corpus_revision(cfg.db_path)
            if revision != self._revision:
                self._retriever = Retriever(cfg.db_path, cfg.backend, cfg.embedding_model)
                self._revision = revision
            return self._retriever

    def search(self, query, profile="", level="all", remote_only=False, location="", use_llm=False):
        """Выполнить поиск и при необходимости запросить объяснение."""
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
            except rag.ExplanationError as exc:
                result.notice = f"{exc} Показаны результаты поиска по базе."
            except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
                # Do not log request URLs, headers, raw provider errors or personal prompts.
                result.notice = "AI-объяснение недоступно. Показаны результаты поиска по базе."
        return result
