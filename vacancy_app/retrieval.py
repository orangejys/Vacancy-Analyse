"""Лексическое и гибридное ранжирование фрагментов вакансий."""

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from .db import load_corpus
from .skills import expand_query, extract_skills, required_skills


@lru_cache(maxsize=1)
def load_embedding_model(name: str):
    """Загрузить модель эмбеддингов и настроить число потоков CPU."""
    try:
        import torch
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError("Для e5 установи: pip install -r requirements-ml.txt") from exc
    # Avoid CPU oversubscription on laptops and shared servers.
    torch.set_num_threads(max(1, int(os.getenv("EMBEDDING_CPU_THREADS", "2"))))
    return SentenceTransformer(name)


@dataclass
class Hit:
    """Найденная вакансия с фрагментом, рейтингом и навыками."""
    job: dict
    snippet: str
    score: float
    matched: list[str]
    other_mentions: list[str]
    skills_to_learn: list[str] = field(default_factory=list)


class Retriever:
    """Поисковый индекс корпуса и правила отбора вакансий."""
    def __init__(self, path: Path, backend="tfidf", model_name="intfloat/multilingual-e5-small"):
        """Загрузить корпус и построить или восстановить векторы."""
        if backend not in {"tfidf", "e5"}:
            raise ValueError("RETRIEVAL_BACKEND должен быть tfidf или e5")
        self.jobs, self.chunks, self.sync = load_corpus(path)
        self.backend = backend
        self.lock = Lock()
        self.vectors = None
        if not self.chunks:
            return
        texts = [chunk["text"] for chunk in self.chunks]
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, norm="l2")
        self.lexical_vectors = self.vectorizer.fit_transform(texts)
        if backend == "tfidf":
            self.vectors = self.lexical_vectors
        else:
            self.model = load_embedding_model(model_name)
            fingerprint = hashlib.sha256(json.dumps([model_name, texts], ensure_ascii=False).encode()).hexdigest()
            cache = path.parent / "index" / f"{fingerprint}.npz"
            cache.parent.mkdir(parents=True, exist_ok=True)
            if cache.exists():
                with np.load(cache, allow_pickle=False) as archive:
                    self.vectors = archive["vectors"]
            else:
                self.vectors = self.model.encode(
                    ["passage: " + text for text in texts],
                    normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=True,
                )
                with tempfile.NamedTemporaryFile(dir=cache.parent, suffix=".npz", delete=False) as temp:
                    np.savez_compressed(temp, vectors=self.vectors)
                    temp_path = temp.name
                os.replace(temp_path, cache)

    def search(self, query: str, profile="", level="all", remote_only=False, location="", top_k=10) -> list[Hit]:
        """Отобрать вакансии по запросу и фильтрам и сопоставить навыки."""
        query = (query or "").strip()
        profile = (profile or "").strip()
        location = (location or "").strip().casefold()
        level = level or "all"
        if len(query) > 2000 or len(profile) > 2000 or len(location) > 120:
            raise ValueError("Запрос и профиль: до 2000 символов, регион: до 120")
        if self.vectors is None:
            return []
        limit = max(1, min(int(top_k), 10))
        if not (query or profile):
            recent = sorted(
                self.jobs.values(),
                key=lambda job: (job["posted_at"][:10], job["fetched_at"]),
                reverse=True,
            )
            ranked = ((job, " ".join(job["description"].split()[:160]), 0.0) for job in recent)
        else:
            ranked = self._rank(query, profile)
        candidate = extract_skills(profile)
        hits = []
        seen_roles = set()
        for job, snippet, score in ranked:
            role_key = (job["company"].casefold(), job["title"].casefold())
            if role_key in seen_roles:
                continue
            if level != "all" and job["level"] != level:
                continue
            if remote_only and not job["remote"]:
                continue
            if location and location not in job["location"].casefold():
                continue
            mentioned = extract_skills(job["description"])
            required = required_skills(job["description"]) if candidate else set()
            matched_required = required & candidate
            to_learn = []
            if len(matched_required) >= 2 and len(matched_required) * 3 >= len(required) * 2:
                to_learn = sorted(required - candidate)[:3]
            hits.append(Hit(
                job=job, snippet=snippet, score=score,
                matched=sorted(mentioned & candidate), other_mentions=sorted(mentioned - candidate),
                skills_to_learn=to_learn,
            ))
            seen_roles.add(role_key)
            if len(hits) >= limit:
                break
        return hits

    def _rank(self, query: str, profile: str):
        """Выдать подходящие фрагменты в порядке убывания рейтинга."""
        text = query + ("\nНавыки кандидата: " + profile if profile.strip() else "")
        query_lexical = self.vectorizer.transform([expand_query(text)])
        lexical_scores = (self.lexical_vectors @ query_lexical.T).toarray().ravel()
        if self.backend == "tfidf":
            scores = lexical_scores
            eligible = scores >= 0.04
        else:
            # A semantic model always has nearest neighbours, even for an unrelated
            # question. Require some lexical evidence in this small demo corpus.
            if lexical_scores.max() < 0.025:
                return
            with self.lock:
                query_vector = self.model.encode("query: " + text, normalize_embeddings=True, convert_to_numpy=True)
            # Normalized vectors: dot product = cosine similarity.
            semantic_scores = self.vectors @ query_vector
            # A starting cutoff, NOT a calibrated probability. Tune on labelled queries.
            eligible = semantic_scores >= 0.77
            # Exact technology names are useful alongside cross-language meaning.
            scores = 0.65 * semantic_scores + 0.35 * lexical_scores
        for i in np.argsort(-scores, kind="stable"):
            if eligible[i]:
                chunk = self.chunks[int(i)]
                yield self.jobs[chunk["vacancy_id"]], chunk["text"], float(scores[i])
