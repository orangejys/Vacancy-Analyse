"""Опциональное временное HTTPS-демо: python preview.py. Печатает публичный URL."""
import os

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

from vacancy_app.config import ROOT, settings
from vacancy_app.service import VacancyService
from vacancy_app.ui import create_ui, ui_assets

if __name__ == "__main__":
    create_ui(VacancyService(settings)).launch(
        share=True, server_name="0.0.0.0", server_port=int(os.getenv("PORT", "7860")),
        footer_links=[], show_error=False, enable_monitoring=False,
        blocked_paths=[str(ROOT / ".env"), str(settings.db_path.parent)], **ui_assets(),
    )
