"""Upload, review, line edits and download."""

import io
import re
from urllib.parse import urlsplit

from docx import Document
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response

from .. import config, db
from ..services import ai, analyzer, feedback, matcher, reader, reviewer
from ..web import current_resume, current_user, go, page

router = APIRouter()
DEFAULT_ROLE = next(iter(matcher.ROLES))
MAX_BYTES = config.MAX_UPLOAD_MB * 1024 * 1024


def upload_page(request, has_resume, error="", role="", job_post="", status=200):
    return page(
        request,
        "upload.html",
        status,
        roles=list(matcher.ROLES),
        role=role or DEFAULT_ROLE,
        job_post=job_post,
        error=error,
        max_mb=config.MAX_UPLOAD_MB,
        ai_host=urlsplit(config.AI_BASE_URL).netloc if ai.enabled() else "",
        need=request.session.pop("need", ""),
        tab="review",
        crumbs=[("Resume Analysis", "/review"), ("Upload", "")] if has_resume else [("Upload your resume", "")],
        has_resume=has_resume,
    )


@router.get("/upload")
def upload_form(request: Request, user=Depends(current_user)):
    old = db.get_resume(user["id"])
    return upload_page(request, bool(old), role=old["role"] if old else "")


@router.post("/upload")
def upload(
    request: Request,
    tasks: BackgroundTasks,
    file: UploadFile = File(None),
    role: str = Form(""),
    job_post: str = Form(""),
    user=Depends(current_user),
):
    job_post = job_post.strip()[:10000]
    if role not in matcher.ROLES:
        role = DEFAULT_ROLE
    try:
        if not file or not file.filename:
            raise reader.CannotRead("Choose your resume file first.")
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise reader.CannotRead(f"This file is bigger than {config.MAX_UPLOAD_MB} MB.")
        lines = analyzer.add_rule_notes(reader.split_lines(reader.read_file(file.filename, data)), role)
    except reader.CannotRead as err:
        return upload_page(request, bool(db.get_resume(user["id"])), str(err), role, job_post, 400)
    # The score and built-in notes take milliseconds, so show them now. The AI adds its notes afterwards.
    score = analyzer.score(lines, role)["total"]
    db.save_resume(user["id"], file.filename[:120], role, job_post, lines, score)
    reviewer.start(user["id"], {"lines": lines, "role": role, "job_post": job_post}, tasks)
    return go("/review")


@router.get("/review")
def review(request: Request, user=Depends(current_user), resume=Depends(current_resume)):
    info = analyzer.summary(resume["lines"], resume["role"], resume["job_post"])
    return page(
        request,
        "review.html",
        resume=resume,
        info=info,
        fixes=len(info["todo"]) + len(info["missing"]),
        notice=request.session.pop("notice", ""),
        review=reviewer.status(user["id"]),
        tab="review",
        crumbs=[("Resume Analysis", "")],
    )


@router.get("/review/status")
def review_status(user=Depends(current_user)):
    """The page asks this while the AI review runs."""
    status = reviewer.status(user["id"])
    return {"state": status["state"], "seconds": status.get("seconds", 0)}


@router.post("/review/ai")
def run_ai_review(tasks: BackgroundTasks, user=Depends(current_user), resume=Depends(current_resume)):
    """Start the AI review again, or for a resume that never had one."""
    reviewer.start(user["id"], resume, tasks, again=True)
    return go("/review")


@router.post("/review/line/{i}")
def edit_line(
    request: Request, i: int, text: str = Form(""), user=Depends(current_user), resume=Depends(current_resume)
):
    """Saves a line to the improved copy. The original stays next to it and can be put back."""
    lines, text = resume["lines"], re.sub(r"\s+", " ", text).strip()[:1000]
    if 0 <= i < len(lines) and lines[i]["kind"] != "heading" and text:
        blank = analyzer.PLACEHOLDER.search(text)
        if blank and blank.group() not in lines[i].get("original", lines[i]["text"]):
            request.session["notice"] = f"Not saved yet. Replace {blank.group()} with your own fact, or remove it."
        else:
            _change_line(user, resume, i, lambda lines: _improve(lines, i, text, resume["role"]))
    return go(f"/review#line-{i}")


@router.post("/review/line/{i}/undo")
def undo_line(i: int, user=Depends(current_user), resume=Depends(current_resume)):
    _change_line(user, resume, i, lambda lines: _put_back(lines[i]))
    return go(f"/review#line-{i}")


def _change_line(user, resume, i, change):
    def change_all(lines):
        now, seen = lines[i : i + 1], resume["lines"][i : i + 1]
        if i >= 0 and now and seen and now[0]["text"] == seen[0]["text"]:  # nothing newer was saved
            change(lines)
        return lines

    db.change_lines(user["id"], change_all, lambda lines: analyzer.score(lines, resume["role"])["total"])


def _improve(lines, i, text, role):
    line = lines[i]
    line.setdefault("original_note", line["note"])
    line.setdefault("original", line["text"])
    line["text"] = text
    note = analyzer.note_for(line, analyzer.titles(lines)[i], analyzer.about(lines, role))
    line["note"] = note if note and not note["good"] else feedback.make("Read it once more: is every word true?", good=True)


def _put_back(line):
    if "original" in line:
        line["text"] = line.pop("original")
        line["note"] = line.pop("original_note")


@router.get("/review/download")
def download(resume=Depends(current_resume)):
    """A plain Word file with the improved text, ready to paste into your own layout."""
    doc = Document()
    for line in resume["lines"]:
        # Word files cannot hold control characters
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", line["text"])
        if line["kind"] == "heading":
            doc.add_heading(text, 2)
        else:
            doc.add_paragraph(text, style="List Bullet" if line["kind"] == "bullet" else None)
    out = io.BytesIO()
    doc.save(out)
    return Response(
        out.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="resume-improved.docx"'},
    )


@router.post("/review/delete")
def delete_resume(user=Depends(current_user)):
    db.delete_resume(user["id"])
    return go("/upload")
