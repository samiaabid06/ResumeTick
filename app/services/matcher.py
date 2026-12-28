"""Skills, best-fitting role and company matching."""

import json
import re
from urllib.parse import quote_plus

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .. import config


def _load(name):
    return json.loads((config.APP_DIR / "data" / name).read_text(encoding="utf-8"))


SKILLS = _load("skills.json")
ROLES = _load("roles.json")
COMPANIES = _load("companies.json")

# "java" must not match inside "javascript", and "c++" has no word edge after it.
PATTERNS = {
    skill: re.compile(r"(?<![\w+#])(?:" + "|".join(map(re.escape, names)) + r")(?![\w+#])", re.I)
    for skill, names in SKILLS.items()
}

# TF-IDF turns each role description into numbers. Words that are rare across roles count more.
_vectorizer = TfidfVectorizer(stop_words="english", sublinear_tf=True)
_role_names = list(ROLES)
_role_matrix = _vectorizer.fit_transform(
    [ROLES[r]["profile"] + " " + " ".join(ROLES[r]["skills"]) for r in _role_names]
)


def find_skills(text: str) -> list[str]:
    return [skill for skill, pattern in PATTERNS.items() if pattern.search(text)]


def best_role(text: str) -> str | None:
    """The role whose description is closest to the resume (cosine similarity)."""
    scores = cosine_similarity(_vectorizer.transform([text]), _role_matrix)[0]
    top = scores.argmax()
    return _role_names[top] if scores[top] > 0.05 else None


def role_skills(role: str, have: list[str]):
    wanted = ROLES[role]["skills"]
    return [s for s in wanted if s in have], [s for s in wanted if s not in have]


def compare_job_post(job_post: str, resume_text: str):
    """Which skills and frequent words of a job post are in the resume?"""
    if not job_post.strip():
        return None
    have = find_skills(resume_text)
    wanted = find_skills(job_post)
    words = re.findall(r"[a-z]{5,}", job_post.lower())
    known = set(re.findall(r"[a-z]+", resume_text.lower()))
    skill_words = set(re.findall(r"[a-z]+", " ".join(sum(SKILLS.values(), []))))
    counts = {
        w: words.count(w)
        for w in set(words)
        if w not in known and w not in ENGLISH_STOP_WORDS and w not in skill_words
    }
    repeated = sorted((w for w in counts if counts[w] > 1), key=lambda w: (-counts[w], w))[:5]
    return {
        "have": [s for s in wanted if s in have],
        "missing": [s for s in wanted if s not in have],
        "words": repeated,
    }


def listing_id(job) -> str:
    return f"{job['company']}|{job['title']}"


LISTING_IDS = {listing_id(job) for job in COMPANIES}


def match_companies(have: list[str], role: str) -> list[dict]:
    """Companies for a role, the best skill match first."""
    out = []
    for job in COMPANIES:
        if job["role"] != role:
            continue
        got = [s for s in job["skills"] if s in have]
        search = quote_plus(f"{job['company']} {job['title']}")
        out.append(
            {
                **job,
                "id": listing_id(job),
                "have": got,
                "missing": [s for s in job["skills"] if s not in have],
                "share": len(got) / len(job["skills"]),
                "link": f"https://www.linkedin.com/jobs/search/?keywords={search}&location=India",
            }
        )
    return sorted(out, key=lambda c: (-c["share"], c["company"]))
