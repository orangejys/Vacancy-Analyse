"""Проверки фильтров и гибридного ранжирования."""

import numpy as np
import pytest

from vacancy_app.retrieval import Retriever


def test_hard_filters_and_no_relevant_results(db):
    """Проверить фильтры и пустой ответ на нерелевантный запрос."""
    retriever = Retriever(db)
    remote_hits = retriever.search("", remote_only=True)
    assert [hit.job["id"] for hit in remote_hits] == ["py"]
    assert retriever.search("JavaScript React", remote_only=True) == []
    assert retriever.search("JavaScript React", level="junior") == []
    assert retriever.search("Python", location="Казань") == []
    assert retriever.search("zzzzzzqwertyunseen") == []
    assert len(retriever.search(" ")) == 2


@pytest.fixture
def fake_embeddings(monkeypatch):
    """Подставить предсказуемые эмбеддинги вместо модели E5."""
    class FixedEmbeddings:
        """Заглушка энкодера для расчёта ожидаемого рейтинга."""
        def __init__(self):
            """Инициализировать счётчики заглушки."""
            self.index_builds = 0

        def encode(self, texts, **kwargs):
            """Вернуть фиксированные векторы для запроса и фрагментов."""
            if isinstance(texts, str):
                assert texts.startswith("query: ")
                return np.array([1.0, 0.0])
            self.index_builds += 1
            assert all(text.startswith("passage: ") for text in texts)
            return np.array([
                [1.0, 0.0] if "Python" in text else [0.0, 1.0]
                for text in texts
            ])

    embeddings = FixedEmbeddings()
    monkeypatch.setattr("vacancy_app.retrieval.load_embedding_model", lambda _: embeddings)
    return embeddings


def test_hybrid_ranking_combines_semantic_and_lexical_scores(db, fake_embeddings):
    """Сверить гибридный рейтинг со взвешенной суммой."""
    query = "Python FastAPI SQL"
    lexical = Retriever(db).search(query)[0]
    hybrid = Retriever(db, backend="e5").search(query)

    assert [hit.job["id"] for hit in hybrid] == ["py"]
    assert hybrid[0].score == pytest.approx(0.65 + 0.35 * lexical.score)
