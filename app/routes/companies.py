"""Company suggestions and saved companies."""

from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request

from .. import db
from ..services import analyzer, matcher
from ..web import current_resume, current_user, go, page

router = APIRouter()


@router.get("/companies")
def companies(
    request: Request,
    role: str = "",
    saved: int = 0,
    user=Depends(current_user),
    resume=Depends(current_resume),
):
    role = role if role in matcher.ROLES else resume["role"]
    have = matcher.find_skills(analyzer.full_text(resume["lines"]))
    kept = {r["listing"] for r in db.many("SELECT listing FROM saved WHERE user_id = ?", user["id"])}
    if saved:
        found = [c for r in matcher.ROLES for c in matcher.match_companies(have, r) if c["id"] in kept]
    else:
        found = matcher.match_companies(have, role)
    return page(
        request,
        "companies.html",
        companies=found,
        kept=kept,
        role=role,
        roles=list(matcher.ROLES),
        saved=saved,
        tab="companies",
        crumbs=[("Companies", "")],
    )


@router.post("/companies/save")
def save_company(
    listing: str = Form(""), role: str = Form(""), saved: int = Form(0), user=Depends(current_user)
):
    if listing in matcher.LISTING_IDS:
        if db.one("SELECT 1 FROM saved WHERE user_id = ? AND listing = ?", user["id"], listing):
            db.run("DELETE FROM saved WHERE user_id = ? AND listing = ?", user["id"], listing)
        else:
            db.run("INSERT INTO saved VALUES (?, ?)", user["id"], listing)
    return go("/companies?saved=1" if saved else f"/companies?role={quote(role)}")
