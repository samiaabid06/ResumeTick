"""The chat with the coach."""

from fastapi import APIRouter, Depends, Form, Request

from .. import db
from ..services import ai, coach
from ..web import current_resume, current_user, go, page

router = APIRouter()


def chat_history(user_id):
    return [dict(m) for m in db.many("SELECT id, who, text FROM messages WHERE user_id = ? ORDER BY id", user_id)]


@router.get("/coach")
def coach_page(request: Request, user=Depends(current_user), resume=Depends(current_resume)):
    history = chat_history(user["id"])
    asked = {m["text"] for m in history}
    for m in history:
        if m["who"] == "coach":  # saved by an older version, which did not note where an answer came from
            m["who"] = "basic" if "This is the basic answer for now." in m["text"] else "old"
    return page(
        request,
        "coach.html",
        messages=history,
        questions=[q for q in coach.QUESTIONS if q not in asked],
        ai_on=ai.enabled(),
        role=resume["role"],
        filename=resume["filename"],
        tab="coach",
        crumbs=[("AI Coach", "")],
    )


@router.post("/coach")
def ask(
    question: str = Form(""),
    retry: int = Form(0),
    user=Depends(current_user),
    resume=Depends(current_resume),
):
    question = question.strip()[:1000]
    if question:
        history = chat_history(user["id"])
        if retry and history and history[-1]["who"] != "me":  # replace the question that got an error
            last = max((m["id"] for m in history if m["who"] == "me"), default=0)
            history = [m for m in history if m["id"] < last]
            db.run("DELETE FROM messages WHERE user_id = ? AND id >= ?", user["id"], last)
        replies = coach.answer(resume, history + [{"who": "me", "text": question}])
        db.run("INSERT INTO messages (user_id, who, text) VALUES (?, 'me', ?)", user["id"], question)
        for who, text in replies:
            db.run("INSERT INTO messages (user_id, who, text) VALUES (?, ?, ?)", user["id"], who, text)
    return go("/coach#latest")


@router.post("/coach/clear")
def clear(user=Depends(current_user)):
    db.run("DELETE FROM messages WHERE user_id = ?", user["id"])
    return go("/coach")
