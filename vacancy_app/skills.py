"""Словарь навыков и разбор требований к вакансии."""

import re

# These are mentions, not an automatic list of mandatory requirements.
ALIASES = {
    "Python": ["python", "питон"], "SQL": ["sql"],
    "PostgreSQL": ["postgresql", "postgres"], "Java": ["java"],
    "JavaScript": ["javascript", "js"],
    "C++": ["c++"], "C#": ["c#"], "Go": ["golang", "go"],
    "Ruby": ["ruby", "rails"], "Docker": ["docker"],
    "Kubernetes": ["kubernetes", "k8s"], "Linux": ["linux"],
    "Git": ["git"], "pandas": ["pandas"], "NumPy": ["numpy"],
    "PyTorch": ["pytorch"], "TensorFlow": ["tensorflow"],
    "scikit-learn": ["scikit-learn", "sklearn"],
    "FastAPI": ["fastapi"], "Django": ["django"],
    "React": ["react", "reactjs"], "AWS": ["aws"],
    "Azure": ["azure"], "Terraform": ["terraform"],
    "Excel": ["excel"], "Power BI": ["power bi", "powerbi"],
    "Tableau": ["tableau"], "Airflow": ["airflow", "apacheairflow"],
    "Spark": ["spark", "pyspark"], "Kafka": ["kafka", "apachekafka"],
    "Machine Learning": ["machine learning", "ml", "машинное обучение"],
    "pytest": ["pytest", "py.test"], "CI/CD": ["ci/cd"], "Jenkins": ["jenkins"],
    "Redis": ["redis"], "MongoDB": ["mongodb"], "ClickHouse": ["clickhouse"],
    "OpenCV": ["opencv"], "Elasticsearch": ["elasticsearch"], "REST": ["rest", "restful"],
    "Postman": ["postman"], "Jira": ["jira"], "Hadoop": ["hadoop"],
    "NLP": ["nlp"], "LLM": ["llm"], "Kotlin": ["kotlin"],
    "YTsaurus": ["ytsaurus"], "MuJoCo": ["mujoco"], "Isaac Lab": ["isaaclab", "isaac lab"],
    "HTTP": ["http", "https"], "Flask": ["flask"], "Swift": ["swift"], "GraphQL": ["graphql"],
    "gRPC": ["grpc"], "RabbitMQ": ["rabbitmq"], "TypeScript": ["typescript", "ts"],
    "1С": ["1с", "1c", "1с:предприятие"],
}


def extract_skills(text: str) -> set[str]:
    """Вернуть канонические имена технологий, упомянутых в тексте.

    >>> sorted(extract_skills('Python, PyTorch, Isaac Lab'))
    ['Isaac Lab', 'PyTorch', 'Python']
    """
    return {
        skill for skill, names in ALIASES.items()
        if any(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.IGNORECASE) for name in names)
    }


REQUIREMENT_HEADING = re.compile(
    r"^(?:требования(?: к кандидату)?|квалификация|обязательные навыки|мы ждём, что вы)\s*:",
    re.IGNORECASE,
)
NON_REQUIRED_HEADING = re.compile(
    r"^(?:обязанности|график|занятость|условия|опыт работы \(лет\)|"
    r"навыки из объявления|желательно|будет плюсом(?:, если вы)?|будет преимуществом)\s*(?::|$)",
    re.IGNORECASE,
)
OPTIONAL_OR_ALTERNATIVE = re.compile(
    r"желательн|приветствуется|будет плюсом|преимуществом|необязательн|не требуется|"
    r"\bили\b|\band/or\b|\bor\b",
    re.IGNORECASE,
)


def required_skills(description: str) -> set[str]:
    r"""Take known technologies from explicitly named requirements sections.

    >>> sorted(required_skills('Требования: Python, SQL\nБудет плюсом:\nDocker'))
    ['Python', 'SQL']
    """
    result = set()
    in_requirements = False
    for line in description.splitlines():
        line = line.strip().lstrip("•*- ")
        heading = REQUIREMENT_HEADING.match(line)
        if heading:
            in_requirements = True
            line = line[heading.end():].strip()
        elif NON_REQUIRED_HEADING.match(line):
            in_requirements = False
        if in_requirements and not OPTIONAL_OR_ALTERNATIVE.search(line):
            result.update(extract_skills(line))
    return result


def detect_level(title: str) -> str:
    """Определить уровень вакансии по её заголовку.

    >>> detect_level('Младший разработчик')
    'junior'
    >>> detect_level('Ведущий программист')
    'senior'
    """
    if re.search(r"\b(intern|internship|trainee|junior|младш\w*|начинающ\w*|стаж\w*)\b", title, re.IGNORECASE):
        return "junior"
    if re.search(r"\b(senior|lead|principal|staff|head|architect|ведущ\w*|старш\w*|руководител\w*|архитектор\w*)\b", title, re.IGNORECASE):
        return "senior"
    if re.search(r"\b(mid|middle|intermediate)\b", title, re.IGNORECASE):
        return "middle"
    return "unknown"


def expand_query(text: str) -> str:
    """Small transparent RU→EN vocabulary for the lexical baseline only.

    >>> 'backend' in expand_query('бэкенд разработчик')
    True
    """
    terms = {
        r"аналити\w*": "data analyst analytics",
        r"данн\w*": "data",
        r"разработ\w*": "developer software engineer",
        r"бэкенд\w*|бекенд\w*": "backend",
        r"серверн\w*": "backend server",
        r"фронтенд\w*": "frontend",
        r"стаж\w*|джун\w*": "junior intern trainee",
        r"удал[её]н\w*": "remote",
        r"машинн\w*": "machine learning",
        r"нейросет\w*": "deep learning",
        r"нейронн\w*": "neural networks deep learning",
        r"компьютерн\w*\s+зрен\w*|компьютерн\w*\s+виден\w*": "computer vision opencv",
    }
    additions = [value for pattern, value in terms.items() if re.search(pattern, text, re.IGNORECASE)]
    return text + " " + " ".join(additions)
