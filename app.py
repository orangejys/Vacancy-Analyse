"""Веб-интерфейс и проверка состояния сервиса."""

import os

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

import gradio as gr
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from vacancy_app.config import settings
from vacancy_app.service import VacancyService
from vacancy_app.ui import create_ui, ui_assets

service = VacancyService(settings)
app = FastAPI(title="IT Vacancy Analyzer", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/")
def home():
    """Перенаправить посетителя на веб-интерфейс."""
    return RedirectResponse("/app/")


@app.get("/health")
def health():
    """Вернуть количество вакансий и режим поиска."""
    return {"status": "ok", "vacancies": len(service.retriever.jobs), "backend": settings.backend}


app = gr.mount_gradio_app(app, create_ui(service), path="/app", footer_links=[],
    show_error=False, enable_monitoring=False, blocked_paths=[str(settings.db_path.parent), str(settings.db_path.parent.parent / ".env")],
    **ui_assets())


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "7860")))
