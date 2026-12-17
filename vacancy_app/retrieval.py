import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from .db import load_corpus
from .skills import expand_query, extract_skills


@lru_cache(maxsize=1)
def load_embedding_model(name: str):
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
    job: dict
    snippet: str
    score: float
    matched: list[str]
    other_mentions: list[str]


class Retriever:
    def __init__(self, path: Path, backend="tfidf", model_name="intfloat/multilingual-e5-small"):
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

    def search(self, query: str, profile="", level="all", remote_only=False, location="", top_k=5) -> list[Hit]:
        query = (query or "").strip()
        profile = profile or ""
        location = location or ""
        level = level or "all"
        if not query:
            raise ValueError("Напиши, какую работу ты ищешь")
        if len(query) > 2000 or len(profile) > 2000 or len(location) > 120:
            raise ValueError("Запрос и профиль: до 2000 символов, регион: до 120")
        if self.vectors is None:
            return []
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
                return []
            with self.lock:
                query_vector = self.model.encode("query: " + text, normalize_embeddings=True, convert_to_numpy=True)
            # Normalized vectors: dot product = cosine similarity.
            semantic_scores = self.vectors @ query_vector
            # A starting cutoff, NOT a calibrated probability. Tune on labelled queries.
            eligible = semantic_scores >= 0.77
            # Exact technology names are useful alongside cross-language meaning.
            scores = 0.65 * semantic_scores + 0.35 * lexical_scores
        best = {}
        seen_roles = set()
        for i in np.argsort(-scores, kind="stable"):
            score = float(scores[i])
            if not eligible[i]:
                continue
            chunk = self.chunks[int(i)]
            job = self.jobs[chunk["vacancy_id"]]
            role_key = (job["company"].casefold(), job["title"].casefold())
            if job["id"] in best or role_key in seen_roles:
                continue
            if level != "all" and job["level"] != level:
                continue
            if remote_only and not job["remote"]:
                continue
            if location.strip() and location.casefold().strip() not in job["location"].casefold():
                continue
            mentioned = extract_skills(job["description"])
            candidate = extract_skills(profile)
            best[job["id"]] = Hit(
                job=job, snippet=chunk["text"], score=score,
                matched=sorted(mentioned & candidate), other_mentions=sorted(mentioned - candidate),
            )
            seen_roles.add(role_key)
            if len(best) >= max(1, min(int(top_k), 10)):
                break
        return list(best.values())
