"""The first page after logging in: where things stand and what to do next."""

from fastapi import APIRouter, Depends, Request

from .. import db
from ..services import ai, analyzer, coach, matcher, reviewer
from ..web import current_user, page

router = APIRouter()


@router.get("/dashboard")
def dashboard(request: Request, user=Depends(current_user)):
    resume = db.get_resume(user["id"])
    data = {"first_name": user["name"].split()[0], "resume": resume, "ai_on": ai.enabled(), "tab": "dashboard"}
    if resume:
        info = analyzer.summary(resume["lines"], resume["role"], resume["job_post"])
        data |= {
            "info": info,
            "fixes": len(info["todo"]) + len(info["missing"]),
            "weak": [(i, line) for i, line in enumerate(resume["lines"]) if line in info["todo"]][:3],
            "review": reviewer.status(user["id"]),
            "history": db.get_history(user["id"]),
            "companies": matcher.match_companies(info["skills"], resume["role"])[:3],
            "questions": coach.QUESTIONS[:3],
        }
    return page(request, "dashboard.html", **data)
