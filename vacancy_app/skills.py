import re

# These are mentions, not an automatic list of mandatory requirements.
ALIASES = {
    "Python": ["python", "питон"], "SQL": ["sql"],
    "PostgreSQL": ["postgresql", "postgres"], "Java": ["java"],
    "JavaScript": ["javascript", "js"], "TypeScript": ["typescript"],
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
    "Tableau": ["tableau"], "Airflow": ["airflow"],
    "Spark": ["spark", "pyspark"], "Kafka": ["kafka"],
    "Machine Learning": ["machine learning", "ml", "машинное обучение"],
    "1С": ["1с", "1c", "1с:предприятие"],
}


def extract_skills(text: str) -> set[str]:
    return {
        skill for skill, names in ALIASES.items()
        if any(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I) for name in names)
    }


def detect_level(title: str) -> str:
    if re.search(r"\b(intern|internship|trainee|junior|младш\w*|начинающ\w*|стаж\w*)\b", title, re.I):
        return "junior"
    if re.search(r"\b(senior|lead|principal|staff|head|architect|ведущ\w*|старш\w*|руководител\w*|архитектор\w*)\b", title, re.I):
        return "senior"
    if re.search(r"\b(mid|middle|intermediate)\b", title, re.I):
        return "middle"
    return "unknown"


def expand_query(text: str) -> str:
    """Small transparent RU→EN vocabulary for the lexical baseline only."""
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
    additions = [value for pattern, value in terms.items() if re.search(pattern, text, re.I)]
    return text + " " + " ".join(additions)
