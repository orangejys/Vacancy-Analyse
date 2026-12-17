import json
from html import escape

import gradio as gr

from .config import ROOT
from .service import VacancyService
from .telegram_auth import LLMLimiter, verify_init_data

LEVELS = {
    "junior": "Junior / стажировка",
    "middle": "Middle",
    "senior": "Senior / Lead",
    "unknown": "Уровень не указан",
}
EXAMPLES = (
    ("Python и SQL", "Python и SQL"),
    ("Стажировка", "Стажировка по Python"),
    ("Тестирование", "Тестировщик Linux"),
)
INITIAL_RESULTS = '<p class="result-state">Здесь появятся вакансии по твоему запросу.</p>'


def render_result(result, profile=""):
    if not result.hits:
        return f'<p class="result-state" role="status">{escape(result.summary)}</p>'

    parts = [f'<div class="answer"><h2>Подборка вакансий</h2><p>{escape(result.summary)}</p></div>']
    if result.notice:
        parts.append(f'<p class="result-state" role="status">{escape(result.notice)}</p>')

    explanations = {row["id"]: row for row in result.ai["recommendations"]} if result.ai else {}
    for hit in result.hits:
        job = hit.job
        work_format = '<span>Удалённая работа</span>' if job["remote"] else ""
        parts.append(f'''<article class="job-card">
          <div class="card-top">
            <h3>{escape(job['title'])}</h3>
            <span class="similarity" title="Оценка сходства запроса с вакансией">Рейтинг {hit.score:.3f}</span>
          </div>
          <p class="company">{escape(job['company'])}</p>
          <div class="tags"><span>{escape(LEVELS[job['level']])}</span>{work_format}</div>
          <p class="meta">{escape(job['location'])} · {escape(job['salary'])}</p>''')
        if job["id"] in explanations:
            row = explanations[job["id"]]
            parts.append(f'<p class="reason">{escape(row["reason"])}</p>')
            if row["caveats"]:
                parts.append(f'<p class="muted">Что проверить: {escape(row["caveats"])}</p>')
        if profile and profile.strip():
            matched = ", ".join(hit.matched) or "совпадений по словарю нет"
            other = ", ".join(hit.other_mentions) or "нет"
            parts.append(f'<p class="skills"><strong>Совпадения с профилем</strong> · {escape(matched)}</p>')
            parts.append(f'<p class="muted">Другие навыки в описании · {escape(other)}</p>')
        parts.append(f'''<details><summary>Фрагмент объявления</summary><p class="excerpt">{escape(hit.snippet)}</p></details>
          <div class="card-bottom"><a href="{escape(job['url'], quote=True)}" target="_blank" rel="noopener noreferrer">Открыть на {escape(job['source'])} ↗</a>
          <span class="muted">В базе с {escape(job['fetched_at'][:10])}</span></div>
        </article>''')
    return "\n".join(parts)


def create_ui(service: VacancyService):
    limiter = LLMLimiter()
    cfg = service.settings
    ready_ai = bool(cfg.openrouter_key and cfg.llm_model and cfg.bot_token and cfg.allow_public_llm)
    jobs = service.retriever.jobs
    remote_count = sum(job["remote"] for job in jobs.values())
    dates = ", ".join(row["synced_at"][:10] for row in service.retriever.sync)
    snapshot_info = f"Дата снимка: {dates}." if dates else "Дата снимка пока недоступна."

    def run(query, profile, level, remote, location, use_llm, init_data):
        query, profile, location = query or "", profile or "", location or ""
        try:
            if use_llm:
                if not ready_ai:
                    raise ValueError("AI-объяснение ещё не настроено. Поиск доступен без него.")
                user_id = verify_init_data(init_data, cfg.bot_token)
                limiter.take(user_id)
            return render_result(service.search(query, profile, level, remote, location, use_llm), profile)
        except (ValueError, KeyError, TypeError) as exc:
            raise gr.Error(str(exc)) from None

    with gr.Blocks(title="IT Vacancy Analyzer", analytics_enabled=False, fill_width=True) as demo:
        gr.HTML(f'''<header class="search-header">
          <p class="dataset">Работа России <span>·</span> {len(jobs)} в базе</p>
          <h1>IT-вакансии в России</h1>
          <p class="intro">Укажи должность или технологии, с которыми хочешь работать.</p>
        </header>''', elem_classes="plain-html")
        with gr.Column(elem_id="search-form"):
            query = gr.Textbox(
                label="Поисковый запрос",
                placeholder="Например, Python backend и SQL",
                lines=2,
                max_lines=5,
                max_length=2000,
                elem_id="query",
            )
            search = gr.Button("Найти вакансии", variant="primary", size="lg", elem_id="search-submit")
            with gr.Row(elem_id="search-examples"):
                for label, example in EXAMPLES:
                    button = gr.Button(label, size="sm", scale=0, min_width=0)
                    button.click(
                        fn=None,
                        js=f"() => [{json.dumps(example, ensure_ascii=False)}]",
                        outputs=query,
                        api_name=False,
                    )

            with gr.Accordion("Навыки и фильтры", open=False, elem_id="search-filters"):
                profile = gr.Textbox(label="Мои навыки", placeholder="Python, SQL, pandas, Git", lines=2, max_length=2000)
                with gr.Row():
                    level = gr.Dropdown(label="Уровень в заголовке", choices=[("Любой", "all")] + [
                        (value, key) for key, value in LEVELS.items()
                    ], value="all")
                    location = gr.Textbox(label="Город или регион", placeholder="Например, Москва", max_length=120)
                remote = gr.Checkbox(
                    label="Только подтверждённая удалёнка",
                    info=f"Вакансий с подтверждённой удалёнкой в базе: {remote_count}.",
                    value=False,
                )
            use_llm = gr.Checkbox(
                label="Объяснить подборку через OpenRouter",
                info="В OpenRouter уйдут запрос, навыки и найденные фрагменты вакансий.",
                value=False,
                visible=ready_ai,
                elem_id="telegram-ai",
            )

        init_data = gr.Textbox(visible=False)
        output = gr.HTML(INITIAL_RESULTS, elem_id="results", elem_classes="plain-html")
        with gr.Accordion("О базе вакансий", open=False, elem_id="about-data"):
            gr.Markdown(
                f"{snapshot_info} Источник — [Работа России](https://trudvsem.ru). "
                "Условия работы и актуальность объявления проверь по ссылке в карточке. "
                "Рейтинг отражает сходство с запросом. Фильтр региона ищет по части названия."
            )
        fullscreen = gr.Button("На весь экран", size="sm", elem_id="telegram-fullscreen")

        args = [query, profile, level, remote, location, use_llm, init_data]
        search.click(run, inputs=args, outputs=output, api_name=False, concurrency_limit=2, show_progress="minimal")
        query.submit(run, inputs=args, outputs=output, api_name=False, concurrency_limit=2, show_progress="minimal")
        fullscreen.click(fn=None, js="() => { window.Telegram?.WebApp?.requestFullscreen?.(); }", api_name=False)
        demo.load(fn=None, js="() => [window.Telegram?.WebApp?.initData || '']", outputs=init_data, api_name=False)
    demo.queue(max_size=32)
    return demo


def ui_assets():
    css = (ROOT / "assets/style.css").read_text(encoding="utf-8")
    return dict(
        theme=gr.themes.Soft(primary_hue="teal", neutral_hue="slate"),
        head='<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
             '<script src="https://telegram.org/js/telegram-web-app.js"></script>'
             f'<style>{css}</style>',
        js=(ROOT / "assets/telegram.js").read_text(encoding="utf-8"),
    )
