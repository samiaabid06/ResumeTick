"""Answers from the coach: from the AI when a key is set, otherwise built-in tips from the review.

Every answer says where it came from: "ai" is the AI, "basic" is a built-in tip and "error" is a problem.
"""

from . import ai, analyzer, matcher

QUESTIONS = [
    "What is the weakest part of my resume?",
    "Which skill should I learn next?",
    "Which companies should I apply to?",
    "Am I ready to apply?",
]


def answer(resume, history) -> list[tuple[str, str]]:
    info = analyzer.summary(resume["lines"], resume["role"], resume["job_post"])
    companies = matcher.match_companies(info["skills"], resume["role"])
    tip = basic_tip(resume, history[-1]["text"], companies, info)
    if not ai.enabled():
        return [("basic", tip or NO_TIP)]
    try:
        # Tips and errors were not written by the AI, so it should not read them as its own words.
        talk = [m for m in history if m["who"] in ("me", "ai")]
        return [("ai", ai.coach(resume["lines"], resume["role"], resume["job_post"], talk, companies, info))]
    except ai.AIError as err:
        # Only add a built-in tip when it really answers the question.
        return [("error", str(err))] + ([("basic", tip)] if tip and history[-1]["text"] in QUESTIONS else [])


NO_TIP = (
    "I'm in basic mode, so I can only answer questions about weak lines, skills, companies and whether you're ready. "
    "Add an AI key in the .env file to ask me anything."
)


def basic_tip(resume, question, companies, info) -> str:
    """A tip built from the review, or "" when no rule fits the question."""
    role, q = resume["role"], question.lower()
    has = lambda *words: any(w in q for w in words)
    total = info["score"]["total"]

    if has("compan", "where should i apply", "where to apply"):
        rows = [
            f"{c['company']}, {c['title']}: you have {len(c['have'])} of {len(c['have']) + len(c['missing'])} typical skills"
            for c in companies[:3]
        ]
        return (
            "Start with these:\n\n"
            + "\n".join(rows)
            + "\n\nCheck each one for current openings. The Companies page has the links."
        )
    if has("ready", "score", "apply"):
        if total >= 75:
            return f"Your resume scores {total} of 100 for {role}, so yes, start applying. Adjust your summary and skills to each job post."
        first = (
            info["missing"][0]
            if info["missing"]
            else (
                f"rewrite the line “{info['todo'][0]['text']}”. {info['todo'][0]['note']['missing']}"
                if info["todo"]
                else "Add more of the skills the role asks for."
            )
        )
        return f"Not quite. It scores {total} of 100 for {role}. Do this first: {first}"
    if has("skill", "learn", "course"):
        if not info["learn"]:
            return f"You already list the main {role} skills. Next, show them: add a project line for each one with a result."
        return (
            f"{info['learn'][0]}. It is common in {role} roles and I can't find it on your resume. "
            "Build one small project with it, then add that project as proof."
            + (f"\n\nAfter that: {', '.join(info['learn'][1:3])}." if info["learn"][1:] else "")
        )
    if has("weak", "fix", "improve", "wrong", "better", "suggest", "advice"):
        if info["todo"]:
            line, note = info["todo"][0], info["todo"][0]["note"]
            asks = "\n".join(f"- {ask}" for ask in note["add"])
            return (
                f"This line: “{line['text']}”\n\n{note['note']}. {note['missing']}"
                + (f"\n\nWhat you can add:\n{asks}" if asks else "")
                + (f"\n\nIt could read: “{note['rewrite']}”" if note["rewrite"] else "")
            )
        if info["missing"]:
            return info["missing"][0]
        return "I found no weak lines. Compare it with a real job post next: upload again and paste the post."
    return ""
