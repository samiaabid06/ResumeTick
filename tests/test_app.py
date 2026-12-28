"""Run with:  python -m pytest"""

import importlib
import io
import json
import os
import socket
import tempfile

os.environ["STORAGE_DIR"] = tempfile.mkdtemp()  # never touch your real data
os.environ["AI_API_KEY"] = ""  # nor a real AI key

import httpx
import pytest
from docx import Document
from fastapi.testclient import TestClient

import run
from app import config, db, main, security
from app.main import app
from app.services import ai, analyzer, matcher, reader

RESUME = [
    "Ananya Rao",
    "Pune | ananya@example.com | +91 98765 43210",
    "Summary",
    "Hard working fresher looking for a good opportunity to grow my career.",
    "Experience",
    "Intern, Retail Company",
    "* Responsible for making reports for the sales team.",
    "* Cut weekly reporting from 6 hours to 40 minutes with a Python script.",
    "Skills",
    "Excel, Python, SQL, hard working, JavaScript",
    "Education",
    "BSc Computer Science, Pune University",
]


def docx(lines=RESUME):
    doc, out = Document(), io.BytesIO()
    for line in lines:
        doc.add_paragraph(line)
    doc.save(out)
    return out.getvalue()


def person(email):
    client = TestClient(app)
    r = client.post("/signup", data={"name": "Test", "email": email, "password": "long enough"})
    assert "Add your resume" in r.text
    return client


def upload(client, **data):
    return client.post("/upload", data={"role": "Data analyst", **data}, files={"file": ("cv.docx", docx())})


def test_accounts():
    client = person("a@example.com")
    client.post("/logout")
    assert client.get("/review").url.path == "/login"
    assert "wrong" in client.post("/login", data={"email": "a@example.com", "password": "nope"}).text
    assert (
        client.post("/login", data={"email": "A@example.com", "password": "long enough"}).url.path
        == "/dashboard"
    )
    again = TestClient(app).post(
        "/signup", data={"name": "B", "email": "a@example.com", "password": "long enough"}
    )
    assert "already has an account" in again.text
    assert (
        TestClient(app)
        .post("/signup", data={"name": "B", "email": "b@example.com", "password": "short"})
        .status_code
        == 400
    )


def test_login_limit():
    client = TestClient(app)
    for _ in range(security.MAX_FAILURES):
        client.post("/login", data={"email": "x@example.com", "password": "bad"})
    assert "Too many tries" in client.post("/login", data={"email": "x@example.com", "password": "bad"}).text


def test_review_edit_and_undo():
    client = person("c@example.com")
    html = upload(client).text
    assert (
        "Responsible for making reports" in html
        and 'Made <span class="blank">[number]</span> reports for the sales team' in html
    )
    lines = reader.split_lines(reader.read_file("cv.docx", docx()))
    i = next(n for n, line in enumerate(lines) if line["text"].startswith("Responsible"))
    r = client.post(f"/review/line/{i}", data={"text": "Made reports, which [what improved, with a number]"})
    assert "Not saved yet" in r.text and "Responsible for making" in r.text
    r = client.post(f"/review/line/{i}", data={"text": "Built a weekly report used by 12 managers."})
    assert "Built a weekly report used by 12 managers." in r.text and "Responsible for making" in r.text  # side by side
    word = Document(io.BytesIO(client.get("/review/download").content))
    assert "Built a weekly report used by 12 managers." in [p.text for p in word.paragraphs]
    undone = client.post(f"/review/line/{i}/undo").text
    assert "Responsible for making" in undone and "Built a weekly report" not in undone


def test_score_goes_up_when_lines_improve():
    lines = analyzer.add_rule_notes(reader.split_lines("\n".join(RESUME)))
    before = analyzer.score(lines, "Data analyst")
    assert before["total"] == sum(p[1] for p in before["parts"]) <= 100
    for line in lines:
        if line["text"].startswith("Responsible"):
            line["text"] = "Built a weekly report used by 12 managers."
    assert analyzer.score(lines, "Data analyst")["total"] > before["total"]


def test_people_cannot_see_each_other():
    one, two = person("d@example.com"), person("e@example.com")
    upload(one)
    assert two.get("/review").url.path == "/upload"
    assert "Ananya" not in two.get("/account").text


@pytest.mark.parametrize(
    "name,data",
    [("cv.txt", b"hello"), ("cv.pdf", b"%PDF-1.4 broken"), ("cv.docx", b"PK broken"), ("cv.exe", b"MZ")],
)
def test_bad_files(name, data):
    client = person(f"{name}@example.com")
    r = client.post("/upload", data={"role": "Data analyst"}, files={"file": (name, data)})
    assert r.status_code == 400 and 'role="alert"' in r.text


def test_too_big():
    client = person("big@example.com")
    r = client.post(
        "/upload",
        data={"role": "Data analyst"},
        files={"file": ("a.pdf", b"%PDF" + b"0" * config.MAX_UPLOAD_MB * 1024 * 1024)},
    )
    assert "bigger than 5 MB" in r.text


def test_scripts_in_resume_are_shown_as_text():
    client = person("s@example.com")
    r = client.post(
        "/upload",
        data={"role": "Data analyst"},
        files={"file": ("x.docx", docx(RESUME + ["<script>alert(1)</script>"]))},
    )
    assert "<script>alert(1)" not in r.text and "&lt;script&gt;" in r.text


def test_skills_and_companies():
    assert matcher.find_skills("JavaScript and C++") == ["JavaScript", "C++"]
    assert matcher.best_role("Trained deep learning models in PyTorch for computer vision") == "ML engineer"
    for job in matcher.COMPANIES:
        assert job["role"] in matcher.ROLES and set(job["skills"]) <= set(matcher.SKILLS)
    client = person("f@example.com")
    upload(client)
    page = client.get("/companies").text
    assert "Fractal Analytics" in page
    client.post("/companies/save", data={"listing": "EXL|Analyst", "role": "Data analyst"})
    saved = client.get("/companies?saved=1").text
    assert "EXL" in saved and "Fractal" not in saved


def test_job_post():
    client = person("g@example.com")
    r = upload(client, job_post="We need SQL and Tableau. Forecasting matters. You will do forecasting.")
    assert "You have 1 of the 2 skills" in r.text and "forecasting" in r.text


def test_coach_basic():
    client = person("h@example.com")
    upload(client)
    assert (
        "could describe anyone"
        in client.post("/coach", data={"question": "What is the weakest part of my resume?"}).text
    )
    assert "Power BI" in client.post("/coach", data={"question": "Which skill should I learn next?"}).text
    assert "basic mode" in client.post("/coach", data={"question": "Tell me a story"}).text


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(config, "AI_API_KEY", "test-key")
    monkeypatch.setattr(config, "AI_BASE_URL", "https://ai.example/v1")
    monkeypatch.setattr(config, "AI_MODEL", "test-model")


def test_ai_notes_and_fallback(ai_on, monkeypatch):
    answer = {
        "notes": [
            {"line": 3, "good": False, "note": "AI NOTE", "rewrite": "Raised sales by 40%"},
            {"line": 999, "note": "x"},
        ]
    }
    monkeypatch.setattr(ai, "_ask", lambda m, **_: "```json\n" + json.dumps(answer) + "\n```")
    client = person("i@example.com")
    r = upload(client)
    assert "AI NOTE" in r.text and "Raised sales by 40%" not in r.text  # made-up number refused

    def broken(messages, **_):
        raise ai.AIError

    monkeypatch.setattr(ai, "_ask", broken)
    # A different job post, because the same upload would reuse the answer above.
    assert "did not answer" in upload(client, job_post="We need SQL.").text
    assert "did not answer" in client.post("/coach", data={"question": "Am I ready to apply?"}).text


def test_ai_review_skips_incomplete_notes(ai_on, monkeypatch):
    """A live model once left "note" out of one item, and the whole review was lost."""
    notes = [{"line": 3, "note": "FIRST"}, {"line": 7, "good": True}, "junk", {"note": "x"}, {"line": 6, "note": "LAST"}]
    monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps({"notes": notes}))
    client = person("skip@example.com")
    page = upload(client).text
    assert "FIRST" in page and "LAST" in page and "could not be read" not in page
    for unusable in ([{"line": 3}], "text", None):
        monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps({"notes": unusable}))
        page = upload(client, job_post=f"Post {unusable}").text
        assert "could not be read" in page and "Responsible for making" in page


def test_ai_request(ai_on, monkeypatch):
    seen = {}

    def post(url, **kw):
        seen.update(url=url, **kw)
        body = {"choices": [{"message": {"content": "<think>hmm</think>hi"}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    assert ai._ask([]) == "hi"
    assert seen["url"] == "https://ai.example/v1/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer test-key" and seen["json"]["model"] == "test-model"


def test_wrong_ai_key_is_explained(ai_on, monkeypatch):
    monkeypatch.setattr(
        httpx, "post", lambda url, **kw: httpx.Response(401, request=httpx.Request("POST", url))
    )
    r = upload(person("key@example.com"))
    assert "AI key was not accepted" in r.text and "Responsible for making" in r.text


def test_forms_from_other_sites_are_refused():
    client = person("j@example.com")
    assert client.post("/logout", headers={"origin": "https://evil.example"}).status_code == 403


def test_delete_everything():
    client = person("k@example.com")
    upload(client)
    assert "password is wrong" in client.post("/account/delete", data={"password": "bad"}).text
    client.post("/account/delete", data={"password": "long enough"})
    assert client.get("/review").url.path == "/login"
    from app import db

    assert not db.one("SELECT 1 FROM users WHERE email = 'k@example.com'")


def test_pdf_quirks():
    text = "Projects\n\x7f\nHelped in testing the app\n\u2022\nBuilt a tool that\nsaves time\nExperience\nData Intern, ABC Solutions Private Limited, Pune, June 2025 to August 2025"
    lines = reader.split_lines(text)
    assert [line["text"] for line in lines if line["kind"] == "bullet"] == [
        "Helped in testing the app",
        "Built a tool that saves time",
    ]
    assert analyzer.note_for(lines[-1]) is None  # a job title is not a weak line


def test_healthcheck():
    response = TestClient(app).get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_postgres_placeholder_translation():
    assert db._postgres_sql("SELECT * FROM users WHERE id = ? AND email = ?") == (
        "SELECT * FROM users WHERE id = %s AND email = %s"
    )


def test_complete_user_journey():
    client = person("journey@example.com")
    uploaded = upload(client)
    assert uploaded.status_code == 200 and "Resume score" in uploaded.text
    assert client.get("/review").status_code == 200
    assert client.get("/companies").status_code == 200
    coach_reply = client.post("/coach", data={"question": "What is the weakest part of my resume?"})
    assert coach_reply.status_code == 200 and "could describe anyone" in coach_reply.text
    downloaded = client.get("/review/download")
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert client.post("/review/delete").status_code == 200
    assert client.get("/review").url.path == "/upload"


def test_homepage_and_its_files_load():
    client = TestClient(app)
    home = client.get("/")
    assert home.status_code == 200 and "Know what to fix before a recruiter sees it" in home.text
    for path in ("/static/style.css", "/static/app.js", "/static/logo.svg"):
        assert path in home.text and client.get(path).status_code == 200


def test_api_docs_are_on_locally_and_off_in_production(monkeypatch):
    local = TestClient(app)
    assert "swagger-ui" in local.get("/docs").text
    assert {"/", "/upload", "/review", "/coach", "/healthz"} <= set(local.get("/openapi.json").json()["paths"])
    monkeypatch.setattr(config, "API_DOCS", False)
    public = TestClient(importlib.reload(main).app)
    assert public.get("/").status_code == 200
    assert public.get("/docs").status_code == public.get("/openapi.json").status_code == 404


@pytest.fixture
def other_app():
    """Another program listening on 127.0.0.1, the case Windows does not report."""
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        yield other.getsockname()[1]


def test_start_skips_a_port_used_by_another_app(other_app, monkeypatch):
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.setattr(run, "FIRST_PORT", other_app)
    assert not run.port_is_free(other_app)
    assert run.choose_port() > other_app


def test_start_never_changes_a_port_you_set(other_app, monkeypatch):
    monkeypatch.setenv("PORT", str(other_app))
    with pytest.raises(SystemExit, match="not available"):
        run.choose_port()
    monkeypatch.setattr(run, "port_is_free", lambda port: True)
    assert run.choose_port() == other_app
