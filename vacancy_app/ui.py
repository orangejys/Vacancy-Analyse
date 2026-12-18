"""Форма поиска Gradio и формирование карточек вакансий."""

import json
from base64 import b64encode
from html import escape
from textwrap import shorten

import gradio as gr

from .config import MOSCOW_TIMEZONE, ROOT
from .db import sync_timestamp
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
INITIAL_RESULTS = '<p class="result-state">Нажми «Найти вакансии», чтобы открыть подборку.</p>'
SCROLL_TO_RESULTS = """() => {
    requestAnimationFrame(() => {
        const results = document.getElementById('results');
        const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        results?.scrollIntoView({ block: 'start', behavior: reduceMotion ? 'auto' : 'smooth' });
    });
    return [];
}"""


def bot_avatar():
    """Вернуть HTML аватара, если его файл доступен."""
    path = ROOT / "assets/bot-avatar.png"
    if not path.is_file():
        return ""
    encoded = b64encode(path.read_bytes()).decode("ascii")
    return f'<img class="bot-avatar" src="data:image/png;base64,{encoded}" width="44" height="44" alt="">'


def render_result(result, profile=""):
    """Сформировать HTML выдачи с карточками и уведомлениями."""
    if not result.hits:
        summary = f"{result.summary} {result.notice}".strip()
        return f'<p class="result-state" role="status">{escape(summary)}</p>'

    parts = [f'<div class="answer"><h2>Подборка вакансий</h2><p>{escape(result.summary)}</p></div>']
    if any(hit.score > 0 for hit in result.hits):
        parts.append(
            '<p class="ranking-note">Рейтинг показывает, насколько текст вакансии близок к твоему запросу и навыкам. '
            'Чем выше число, тем выше карточка в подборке.</p>'
        )
    if result.notice:
        parts.append(f'<p class="result-state" role="status">{escape(result.notice)}</p>')

    explanations = {row["id"]: row for row in result.ai["recommendations"]} if result.ai else {}
    for hit in result.hits:
        job = hit.job
        work_format = '<span>Удалённая работа</span>' if job["remote"] else ""
        score = f'<span class="similarity">Рейтинг {hit.score:.3f}</span>' if hit.score > 0 else ""
        parts.append(f'''<article class="job-card">
          <div class="card-top">
            <h3>{escape(job['title'])}</h3>
            {score}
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
            matched = ", ".join(hit.matched) or "Совпадений по словарю нет"
            parts.append(f'<p class="skills"><strong>Совпали с твоим профилем</strong> · {escape(matched)}</p>')
            if hit.skills_to_learn:
                suggestions = ", ".join(hit.skills_to_learn)
                parts.append(
                    f'<p class="skills-to-learn"><strong>Что подтянуть для этой вакансии</strong> · '
                    f'{escape(suggestions)}</p>'
                )
        preview = hit.snippet.partition("\n")[2] or hit.snippet
        preview = shorten(preview, width=260, placeholder="…")
        parts.append(f'''<p class="vacancy-preview">{escape(preview)}</p>
          <div class="card-bottom"><a href="{escape(job['url'], quote=True)}" target="_blank" rel="noopener noreferrer">Открыть объявление ↗</a>
          <span class="muted">{escape(job['source'])}</span></div>
        </article>''')
    return "\n".join(parts)


def create_ui(service: VacancyService):
    """Собрать форму и подключить обработчики поиска."""
    limiter = LLMLimiter()
    cfg = service.settings
    ready_ai = bool(cfg.openrouter_key and cfg.llm_model and cfg.bot_token and cfg.allow_public_llm)
    avatar = bot_avatar()

    def corpus_info():
        """Подготовить сведения о загруженном корпусе и удалёнке."""
        index = service.retriever
        header = f'''<header class="search-header">
          <div class="heading-row">{avatar}<h1>Подбор IT-вакансий</h1></div>
          <p class="dataset">Вакансий в базе: {len(index.jobs)}</p>
        </header>'''
        sources = "\n".join(
            f"- {row['source']} · {sync_timestamp(row['synced_at']).astimezone(MOSCOW_TIMEZONE).date()}"
            for row in index.sync
        )
        info = f"Снимки источников\n\n{sources}" if sources else "База пока пуста."
        has_remote = any(job["remote"] for job in index.jobs.values())
        return header, f"{info}\n\nАктуальность вакансии проверь по ссылке в карточке.", has_remote

    def show_corpus_info():
        """Вернуть обновления элементов формы после загрузки корпуса."""
        header, info, has_remote = corpus_info()
        return header, info, gr.update(visible=has_remote)

    initial_header, initial_info, initial_has_remote = corpus_info()

    def enable_ai_switch(init_data):
        """Разрешить переключатель ИИ после проверки данных Telegram."""
        try:
            verify_init_data(init_data, cfg.bot_token)
        except (ValueError, KeyError, TypeError):
            return gr.update()
        return gr.update(interactive=True, info="ИИ получит запрос, указанные навыки и фрагменты вакансий.")

    def run(query, profile, level, remote, location, use_llm, init_data):
        """Проверить доступ к AI и выполнить поиск по полям формы."""
        query, profile, location = query or "", profile or "", location or ""
        ranked = bool(query.strip() or profile.strip())
        notice = ""
        if use_llm and ranked:
            try:
                if not ready_ai:
                    raise ValueError("AI-объяснение ещё не настроено.")
                user_id = verify_init_data(init_data, cfg.bot_token)
                limiter.take(user_id)
            except ValueError as exc:
                notice = str(exc)
                use_llm = False
            except (KeyError, TypeError):
                notice = "Открой Mini App заново через Telegram-бота."
                use_llm = False
        try:
            result = service.search(query, profile, level, remote, location, use_llm)
            if notice:
                result.notice = notice
            return render_result(result, profile), *show_corpus_info()
        except (ValueError, KeyError, TypeError) as exc:
            raise gr.Error(str(exc)) from None

    with gr.Blocks(title="IT Vacancy Analyzer", analytics_enabled=False, fill_width=True) as demo:
        dataset = gr.HTML(initial_header, elem_classes="plain-html")
        with gr.Column(elem_id="search-form"):
            query = gr.Textbox(
                label="Какую работу ты ищешь?",
                info="Укажи роль, уровень и технологии. Можно оставить поле пустым и посмотреть последние вакансии.",
                placeholder="Например, Junior Python backend со знанием SQL",
                lines=2,
                max_lines=5,
                max_length=2000,
                elem_id="query",
            )
            use_llm = gr.Checkbox(
                label="Объяснить подборку с ИИ",
                info=("Открой Mini App через Telegram, чтобы включить объяснения."
                      if ready_ai else "AI-объяснение пока не настроено."),
                value=False,
                interactive=False,
                elem_id="telegram-ai",
            )
            search = gr.Button("Найти вакансии", variant="primary", size="lg", elem_id="search-submit")
            gr.HTML('<p class="examples-label">Примеры запросов</p>', elem_classes="plain-html")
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
                profile = gr.Textbox(
                    label="Мои навыки", info="Перечисли технологии, которыми уже владеешь. Сравним их с требованиями.",
                    placeholder="Python, SQL, pandas, Git", lines=2, max_length=2000,
                )
                with gr.Row():
                    level = gr.Dropdown(label="Уровень", choices=[("Любой", "all")] + [
                        (value, key) for key, value in LEVELS.items()
                    ], value="all")
                    location = gr.Textbox(label="Город или регион", placeholder="Например, Москва", max_length=120)
                remote = gr.Checkbox(
                    label="Только подтверждённая удалёнка",
                    value=False,
                    visible=initial_has_remote,
                )
        init_data = gr.Textbox(visible=False)
        output = gr.HTML(INITIAL_RESULTS, elem_id="results", elem_classes="plain-html")
        with gr.Accordion("О базе вакансий", open=False, elem_id="about-data"):
            sources = gr.Markdown(initial_info)

        args = [query, profile, level, remote, location, use_llm, init_data]
        info_outputs = [dataset, sources, remote]
        outputs = [output, *info_outputs]
        gr.on(
            [search.click, query.submit], run, inputs=args, outputs=outputs,
            api_visibility="private", concurrency_limit=2, show_progress="minimal", show_progress_on=output,
        ).success(fn=None, js=SCROLL_TO_RESULTS, queue=False, api_visibility="private")
        demo.load(show_corpus_info, outputs=info_outputs, api_name=False, show_progress="hidden")
        if ready_ai:
            demo.load(
                fn=None, js="() => [window.Telegram?.WebApp?.initData || '']", outputs=init_data,
                api_visibility="private",
            ).success(
                enable_ai_switch, inputs=init_data, outputs=use_llm,
                queue=False, show_progress="hidden", api_visibility="private",
            )
    demo.queue(max_size=32)
    return demo


def ui_assets():
    """Подготовить тему, CSS и JavaScript для Gradio."""
    css = (ROOT / "assets/style.css").read_text(encoding="utf-8")
    return dict(
        theme=gr.themes.Soft(primary_hue="teal", neutral_hue="slate"),
        head='<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
             '<script src="https://telegram.org/js/telegram-web-app.js"></script>'
             f'<style>{css}</style>',
        js=(ROOT / "assets/telegram.js").read_text(encoding="utf-8"),
    )
