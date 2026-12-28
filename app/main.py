"""Creates the ResumeTick app and connects its pages."""

import logging
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import PlainTextResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware

from . import config, db
from .routes import accounts, coach, companies, dashboard, resume
from .web import Redirect, go, page

log = logging.getLogger("resumetick")
if not log.handlers:  # show our own messages in the terminal, with the time
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)

db.init()
# /docs needs openapi.json, so leaving that out turns both off on a public site.
app = FastAPI(title="ResumeTick", redoc_url=None, openapi_url="/openapi.json" if config.API_DOCS else None)
app.mount("/static", StaticFiles(directory=config.APP_DIR / "static"), name="static")
for pages in (accounts, dashboard, resume, coach, companies):
    app.include_router(pages.router)


@app.exception_handler(Redirect)
def do_redirect(request: Request, exc: Redirect):
    return go(exc.to)


@app.exception_handler(HTTPException)
async def http_problem(request: Request, exc: HTTPException):
    """People get a page with a way back. Programs still get JSON."""
    if exc.status_code == 404 and "text/html" in request.headers.get("accept", ""):
        return page(
            request, "error.html", 404, heading="Page not found", text="This address does not exist in ResumeTick."
        )
    return await http_exception_handler(request, exc)


@app.exception_handler(Exception)
def crash(request: Request, exc: Exception):
    """The details go to the server log, never to the page."""
    text = "The problem has been logged. Your saved work is safe. Please try again."
    return page(request, "error.html", 500, heading="Something went wrong", text=text)


@app.middleware("http")
async def same_site_only(request: Request, call_next):
    """Refuse forms sent from other websites."""
    origin = request.headers.get("origin")
    if request.method == "POST" and origin and urlsplit(origin).netloc != request.headers.get("host"):
        return PlainTextResponse("This form was sent from another site.", status_code=403)
    response = await call_next(request)
    if not request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-store"  # don't show a resume after logging out
    return response


app.add_middleware(
    SessionMiddleware,
    secret_key=config.secret_key(),
    same_site="lax",
    https_only=config.COOKIE_SECURE,
    max_age=14 * 24 * 3600,
)


@app.get("/healthz")
def healthcheck():
    """Lightweight health endpoint for hosting-platform checks."""
    try:
        db.one("SELECT 1")
        return {"status": "ok", "database": "ok"}
    except Exception:
        return JSONResponse({"status": "error", "database": "unavailable"}, status_code=503)
