"""Загрузить корпус и подготовить поисковый индекс."""

from vacancy_app.config import settings
from vacancy_app.retrieval import Retriever

if __name__ == "__main__":
    index = Retriever(settings.db_path, settings.backend, settings.embedding_model)
    print(f"Backend: {index.backend}; вакансий: {len(index.jobs)}; фрагментов: {len(index.chunks)}")
    if not index.chunks:
        raise SystemExit("База пуста. Сначала выполни python -m scripts.import_jobs")
