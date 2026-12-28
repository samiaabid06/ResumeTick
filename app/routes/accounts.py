"""Landing page, sign up, log in and account settings."""

import re

from fastapi import APIRouter, Depends, Form, Request

from .. import db, security
from ..web import current_user, go, page

router = APIRouter()


@router.get("/")
def landing(request: Request):
    return page(request, "landing.html")


@router.get("/signup")
@router.get("/login")
def account_form(request: Request):
    if request.session.get("user"):
        return go("/dashboard")
    return page(request, "login.html", signup=request.url.path == "/signup", error="", name="", email="")


@router.post("/signup")
def signup(request: Request, name: str = Form(""), email: str = Form(""), password: str = Form("")):
    name, email = name.strip()[:80], email.strip().lower()
    error = ""
    if not name:
        error = "Enter your name."
    elif len(email) > 200 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        error = "Enter a valid email address."
    elif not 8 <= len(password) <= 200:
        error = "Use a password with at least 8 characters."
    if not error:
        try:
            user_id = db.create_user(name, email, security.hash_password(password))
        except Exception as err:
            if not db.is_integrity_error(err):
                raise
            error = "This email already has an account. Log in instead."
    if error:
        return page(request, "login.html", 400, signup=True, error=error, name=name, email=email)
    request.session.clear()
    request.session["user"] = user_id
    return go("/dashboard")


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form("")):
    email = email.strip().lower()[:200]
    if security.too_many_tries(email):
        error = "Too many tries. Wait 15 minutes and try again."
    else:
        user = db.one("SELECT * FROM users WHERE email = ?", email)
        if security.check_password(password[:200], user["password"] if user else security.DUMMY) and user:
            security.clear_failures(email)
            request.session.clear()
            request.session["user"] = user["id"]
            return go("/dashboard")
        security.record_failure(email)
        error = "The email or password is wrong."
    return page(request, "login.html", 400, signup=False, error=error, name="", email=email)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return go("/")


def account_page(request, user, error="", status=200):
    resume = db.get_resume(user["id"])
    return page(
        request,
        "account.html",
        status,
        user=user,
        resume=resume,
        error=error,
        tab="account",
        crumbs=[("My Account", "")],
    )


@router.get("/account")
def account(request: Request, user=Depends(current_user)):
    return account_page(request, user)


@router.post("/account/delete")
def delete_account(request: Request, password: str = Form(""), user=Depends(current_user)):
    if not security.check_password(password[:200], user["password"]):
        return account_page(request, user, "That password is wrong.", 400)
    db.run("DELETE FROM users WHERE id = ?", user["id"])  # everything else goes with it
    request.session.clear()
    return go("/")
