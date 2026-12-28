"""Helpers shared by all the pages."""

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

from . import config, db
from .services.feedback import PLACEHOLDER

templates = Jinja2Templates(directory=config.APP_DIR / "templates")


def show_blanks(text: str) -> Markup:
    """Marks each [placeholder], so it is clear what the person has to fill in. Everything else is shown as plain text."""
    return Markup(PLACEHOLDER.sub(lambda blank: f'<span class="blank">{blank.group()}</span>', str(escape(text))))


templates.env.filters |= {"blanks": show_blanks, "blanks_in": lambda text: PLACEHOLDER.findall(str(text or ""))}


class Redirect(Exception):
    """Raise this to send the person to another page."""

    def __init__(self, to: str):
        self.to = to


def go(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def page(request: Request, template: str, status: int = 200, /, **data):
    # The menu depends on this alone, so it is the same on every page.
    data["signed_in"] = bool(request.scope.get("session", {}).get("user"))
    return templates.TemplateResponse(request, template, data, status_code=status)


def current_user(request: Request):
    user = db.one("SELECT * FROM users WHERE id = ?", request.session.get("user", 0))
    if not user:
        request.session.clear()
        raise Redirect("/login")
    return user


NEEDS_RESUME = {
    "/review": "Resume Analysis starts with your resume. Add it below.",
    "/coach": "The AI Coach answers from your resume, so add it first.",
    "/companies": "Companies are matched to the skills on your resume, so add it first.",
}


def current_resume(request: Request, user=Depends(current_user)):
    resume = db.get_resume(user["id"])
    if not resume:
        request.session["need"] = NEEDS_RESUME.get(request.url.path, "Add your resume first.")
        raise Redirect("/upload")
    return resume
