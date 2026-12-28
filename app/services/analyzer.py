"""The rule-based review: margin notes and an explainable score. No AI needed."""

import re

from . import feedback, matcher
from .feedback import LONG, PLACEHOLDER, WEAK_START, YEAR, has_result  # noqa: F401  (also used by other modules)

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?:\+?\d[\s()-]?){10,13}")
LINK = re.compile(r"github|linkedin|portfolio|kaggle|behance|https?://|www\.", re.I)
FILLER = re.compile(
    r"hard[- ]?working|team player|quick learner|fast learner|go[- ]getter|self[- ]motivated|"
    r"good opportunity|grow my career|challenging (?:position|role|environment)|dynamic (?:organi[sz]ation|environment)|"
    r"ms office|good communication skills?|punctual|reputed (?:company|organi[sz]ation)",
    re.I,
)
ACTION = re.compile(
    r"^(?:i\s+|we\s+)?(?:\w{2,}ed|built|made|led|wrote|ran|won|cut|grew|taught|set up|sold|drew|drove|gave|kept|began|"
    r"brought|found|held|spoke|took|oversaw)\b",
    re.I,
)
EMPLOYER = re.compile(r"\b(?:ltd|pvt|limited|inc|llp|llc|corp|gmbh|university|college|institute)\b", re.I)


TOOL_LIST = re.compile(r"^(?:tech\w*|tools?|languages?|software|frameworks?|environment|links?|github|demo|duration|team size)\b[^:]{0,20}:", re.I)


def is_label(text: str) -> bool:
    """An employer, place, project name or tool list, such as "Acme Pvt. Ltd. (Retail) Pune, India"."""
    if TOOL_LIST.match(text):
        return True
    if ACTION.match(text) or WEAK_START.match(text):
        return False
    names = [w for w in re.findall(r"[^\W\d_]+", text) if len(w) > 3]
    return bool(EMPLOYER.search(text)) or len(names) >= 2 and sum(w[0].isupper() for w in names) >= 0.7 * len(names)


def is_point(line: dict) -> bool:
    """A line that describes work, as opposed to a job title or a date."""
    text = line["text"]
    if line["section"] not in ("experience", "projects") or is_label(text):
        return False
    words = len(text.split())
    if line["kind"] == "bullet":
        return words >= 3
    # Some PDFs lose their bullet symbols, so a short line that starts with an action counts too.
    # "Handled customer queries" is a sentence, but "Applied Machine Learning" is a title.
    needed = 9 if not (ACTION.match(text) or WEAK_START.match(text)) else 3 if re.match(r"\S+ [a-z]", text) else 4
    return words >= needed and not YEAR.search(text) and "|" not in text


def titles(lines) -> list[str]:
    """For each line, the job title, employer or project name written above it."""
    out, title, done = [], "", True
    for line in lines:
        if line["kind"] == "heading":
            title, done = "", True
        elif is_point(line) or line["kind"] == "bullet":
            done = True
        else:
            title, done = line["text"] if done else f"{title} | {line['text']}", False
        out.append(title)
    return out


def about(lines, role="") -> feedback.About:
    """What the whole resume says, so each note can fit the person."""
    points = [line["text"] for line in lines if is_point(line)]
    strong = [p for p in points if has_result(p) and not WEAK_START.match(p) and len(p.split()) <= 25]
    return feedback.About(
        role=role,
        listed=matcher.find_skills("\n".join(line["text"] for line in lines if line["section"] == "skills")),
        shown=matcher.find_skills("\n".join(points)),
        proof=strong[0] if strong else "",
    )


def note_for(line: dict, title: str = "", person: feedback.About | None = None) -> dict | None:
    """The note for one line, or None when there is nothing to say. feedback.py explains its parts."""
    text, person = line["text"], person or feedback.About()
    if line["kind"] == "heading" or line["section"] in ("top", "education", "other"):
        return None
    if line["section"] in ("skills", "summary"):
        fillers = [found.group() for found in FILLER.finditer(text)]
        if not fillers:
            return None
        fillers = [f[0].upper() + f[1:] for f in fillers]
        return feedback.skills_note(text, fillers, person) if line["section"] == "skills" else feedback.summary_note(fillers[0], person)
    if not is_point(line):
        return None
    return feedback.guide(text, title, line["section"] == "projects", person)


def full_text(lines) -> str:
    return "\n".join(line["text"] for line in lines)


def missing_things(lines) -> list[str]:
    """Whole things that are not on the resume."""
    text = full_text(lines)
    sections = {line["section"] for line in lines}
    out = []
    if not EMAIL.search(text):
        out.append("Add your email address at the top.")
    if not PHONE.search(text):
        out.append("Add a phone number at the top.")
    if not LINK.search(text):
        out.append("Add a GitHub, LinkedIn or portfolio link so recruiters can see your work.")
    if "skills" not in sections:
        out.append("Add a Skills section with a clear heading.")
    if not sections & {"projects", "experience"}:
        out.append("Add a Projects or Experience section. This is the part recruiters read most.")
    if "education" not in sections:
        out.append("Add an Education section.")
    return out


def score(lines, role) -> dict:
    """Out of 100. Each part has its points, its maximum and the reason, all shown to the person."""
    text = full_text(lines)
    sections = {line["section"] for line in lines}
    points = [line["text"] for line in lines if is_point(line)]
    have, missing = matcher.role_skills(role, matcher.find_skills(text))
    clear = [p for p in points if not WEAK_START.match(p) and len(p.split()) <= LONG]
    results = [p for p in points if has_result(p)]
    filler = sum(1 for line in lines if FILLER.search(line["text"]))

    contact = 5 * bool(EMAIL.search(text)) + 4 * bool(PHONE.search(text)) + 6 * bool(LINK.search(text))
    structure = (
        5 * ("skills" in sections)
        + 5 * ("education" in sections)
        + 5 * bool(sections & {"projects", "experience"})
    )
    wording = max(0, 25 * len(clear) / len(points) - 4 * filler) if points else 0
    # Half of the lines having a number is enough for full marks.
    numbers = 20 * min(1, len(results) / len(points) / 0.5) if points else 0
    skills = 25 * len(have) / (len(have) + len(missing))

    def found(checks):
        lacking = [name for name, ok in checks if not ok]
        return "Not found: " + ", ".join(lacking) + "." if lacking else "All found."

    many = len(points) != 1
    lines_are = f"{len(points)} work line{'s' if many else ''}"
    contact_why = found([("email", EMAIL.search(text)), ("phone", PHONE.search(text)), ("link to your work", LINK.search(text))])
    structure_why = found(
        [
            ("Skills", "skills" in sections),
            ("Education", "education" in sections),
            ("Projects or Experience", sections & {"projects", "experience"}),
        ]
    )
    wording_why = numbers_why = "No lines about your work were found."
    if points:
        wording_why = f"{len(clear)} of {lines_are} start clearly and stay short."
        if filler:
            wording_why += f" {filler} line{'s use' if filler > 1 else ' uses'} filler like “hard working”."
        numbers_why = f"{len(results)} of {lines_are} {'have' if many else 'has'} a number. Half is enough for full marks."
    parts = [
        ("Contact details", round(contact), 15, contact_why),
        ("Sections", structure, 15, structure_why),
        ("Clear wording", round(wording), 25, wording_why),
        ("Results with numbers", round(numbers), 20, numbers_why),
        (f"{role} skills", round(skills), 25, f"You list {len(have)} of the {len(have) + len(missing)} skills this role often asks for."),
    ]
    return {"total": sum(p[1] for p in parts), "parts": parts}


def add_rule_notes(lines, role=""):
    person = about(lines, role)
    for line, title in zip(lines, titles(lines)):
        line["note"] = note_for(line, title, person)
    return lines


def _update_notes(lines, role):
    """Notes saved by an older version have fewer parts. Give them the parts they lack."""
    old = [i for i, line in enumerate(lines) if line.get("note") and "missing" not in line["note"]]
    if not old:
        return
    person, above = about(lines, role), titles(lines)
    for i in old:
        line, note = lines[i], lines[i]["note"]
        fresh = note_for(line, above[i], person) or feedback.make("")
        if note.get("ai") and not note["good"]:
            builtin = [part for part in ("missing", "add", "plain") if fresh[part]]
            line["note"] = fresh | {k: v for k, v in note.items() if v} | {"good": False, "builtin": builtin}
        elif note.get("ai") or "original" in line or not fresh["note"]:
            line["note"] = feedback.make("") | note
        else:
            line["note"] = fresh


def summary(lines, role, job_post=""):
    """Everything the review and coach pages need."""
    _update_notes(lines, role)
    text = full_text(lines)
    have = matcher.find_skills(text)
    _, missing_skills = matcher.role_skills(role, have)
    todo = [line for line in lines if line.get("note") and not line["note"]["good"]]
    return {
        "score": score(lines, role),
        "missing": missing_things(lines),
        "skills": have,
        "learn": missing_skills,
        "best_role": matcher.best_role(text),
        "job": matcher.compare_job_post(job_post, text),
        "todo": todo,
        "ai_cards": sum(1 for line in todo if line["note"].get("ai")),
    }
