"""Navigation, the dashboard, the background AI review and the coach. The AI is always faked here."""

import json
import logging
import re
import sqlite3
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.main import app
from app.services import ai, analyzer, reader, reviewer
from test_app import RESUME, ai_on, docx, person, upload  # noqa: F401

MENU = ["/dashboard", "/review", "/coach", "/companies", "/account"]
NOTES = {
    "overview": "Your Python script is the strongest line.",
    "steps": ["Add a link to your work.", "Learn Power BI."],
    "notes": [{"line": 6, "good": False, "note": "Says nothing about the result.", "rewrite": "Made reports for the sales team, [result]"}],
}


def user_id(email):
    return db.one("SELECT id FROM users WHERE email = ?", email)["id"]


def menu(html):
    bar = html[html.index("<header") : html.index("</header>")]
    return re.findall(r'<a href="(/\w+)"', bar), "Log out" in bar


# --- Navigation ---


def test_every_page_has_the_same_menu_and_a_way_out():
    client = person("menu@example.com")
    assert menu(client.get("/upload").text) == (MENU, True)
    upload(client)
    for path in MENU + ["/upload"]:
        page = client.get(path)
        assert page.url.path == path and menu(page.text) == (MENU, True), path
        assert 'class="logo" href="/dashboard"' in page.text
        assert ('aria-label="Breadcrumb"' in page.text) == (path != "/dashboard")
        assert page.text.count('aria-current="page"') == (1 if path == "/dashboard" else 2)
    for label in ("Dashboard", '<span class="long">Resume </span>Analysis', "AI Coach", "Companies", '<span class="long">My </span>Account'):
        assert f"<span>{label}</span></a>" in page.text  # one box, so the space inside the label is kept
    home = client.get("/").text
    assert "Open my dashboard" in home and "Sign up" not in home


def test_signup_and_login_open_the_dashboard():
    client = person("start@example.com")
    first = client.get("/dashboard").text
    assert "Welcome to ResumeTick, Test" in first and 'href="/upload"' in first and "need a resume first" in first
    assert "Resume score" not in first  # no score is shown before there is one
    assert client.get("/login").url.path == client.get("/signup").url.path == "/dashboard"
    client.post("/logout")
    r = client.post("/login", data={"email": "start@example.com", "password": "long enough"})
    assert r.url.path == "/dashboard"


def test_pages_say_why_they_need_a_resume():
    client = person("need@example.com")
    for path, reason in (("/review", "starts with your resume"), ("/coach", "answers from your resume"), ("/companies", "matched to the skills")):
        page = client.get(path)
        assert page.url.path == "/upload" and reason in page.text
    assert "answers from your resume" not in client.get("/upload").text


def test_nothing_opens_without_logging_in():
    client = person("out@example.com")
    upload(client)
    assert client.post("/logout").url.path == "/"
    for c in (client, TestClient(app)):
        for path in MENU + ["/upload", "/review/status", "/review/download"]:
            assert c.get(path).url.path == "/login", path
        for path in ("/upload", "/coach", "/coach/clear", "/review/ai", "/review/delete", "/account/delete"):
            assert c.post(path).url.path == "/login", path


def test_unknown_address_has_a_way_back():
    page = person("lost@example.com").get("/nope", headers={"accept": "text/html"})
    assert page.status_code == 404 and "Page not found" in page.text and "Go to my dashboard" in page.text
    assert TestClient(app).get("/nope").json() == {"detail": "Not Found"}


def test_crash_page_shows_no_details(monkeypatch, caplog):
    client = person("crash@example.com")
    monkeypatch.setattr(db, "get_resume", lambda user: 1 / 0)
    page = TestClient(app, cookies=client.cookies, raise_server_exceptions=False).get("/dashboard")
    assert page.status_code == 500 and "Something went wrong" in page.text and "ZeroDivision" not in page.text


# --- The dashboard and the history ---


def test_dashboard_shows_the_real_analysis_and_history():
    client = person("dash@example.com")
    upload(client)
    review = client.get("/review").text
    page = client.get("/dashboard").text
    score = re.search(r"<b>(\d+)</b> of 100", page).group(1)
    assert f"<b>{score}</b> of 100" in review
    assert "Hard working fresher" in page and "Power BI" in page and page.count("<time") == 1
    upload(client, role="ML engineer")
    client.post("/logout")
    client.post("/login", data={"email": "dash@example.com", "password": "long enough"})
    page = client.get("/dashboard").text
    assert page.count("<time") == 2 and "ML engineer" in page and "Data analyst" in page
    client.post("/review/delete")
    assert "Welcome to ResumeTick" in client.get("/dashboard").text and not db.get_history(user_id("dash@example.com"))


def test_history_keeps_the_score_after_edits():
    client = person("edits@example.com")
    upload(client)
    me = user_id("edits@example.com")
    before = db.get_history(me)[0]["score"]
    client.post("/review/line/6", data={"text": "Built a weekly report used by 12 managers."})
    assert db.get_history(me)[0]["score"] > before
    client.post("/review/line/6/undo")
    assert db.get_history(me)[0]["score"] == before


def test_every_part_of_the_score_has_a_reason():
    page = upload(person("why@example.com")).text
    for why in ("Not found: link to your work.", "1 of 2 work lines start clearly", "1 of 2 work lines have a number", "skills this role often asks for"):
        assert why in page


# --- The built-in checks ---


def test_employer_names_are_not_weak_lines():
    employer = "Bennett Coleman & Co. Ltd. (The Times Group – TGIT) Noida, India"
    for text in (employer, "* " + employer, "Smart Attendance and Face Recognition System Using Deep Learning Models"):
        line = reader.split_lines("Experience\n" + text)[1]
        assert not analyzer.is_point(line) and analyzer.note_for(line) is None
    for text in ("Built the Times Group dashboard in React.", "Responsible for making reports for the sales team."):
        assert analyzer.is_point(reader.split_lines("Experience\n" + text)[1])


def test_lost_bullet_symbols_do_not_change_the_score():
    with_bullets = reader.split_lines("\n".join(RESUME))
    without = reader.split_lines("\n".join(line.removeprefix("* ") for line in RESUME))
    assert analyzer.score(with_bullets, "Data analyst") == analyzer.score(without, "Data analyst")
    short, title = reader.split_lines("Experience\nHandled customer queries.\nApplied Machine Learning")[1:]
    assert analyzer.is_point(short) and not analyzer.is_point(title)


# --- The background AI review ---


def test_upload_does_not_wait_for_the_ai(ai_on, monkeypatch):
    """The redirect is sent first. The AI is only asked after that."""
    monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps(NOTES))
    order = []
    monkeypatch.setattr(reviewer, "_run", lambda *args: order.append("ai"))
    client = person("fast@example.com")
    page = upload(client).text
    assert order == ["ai"] and "AI review is still running" in page and "Resume score" in page
    assert client.get("/review/status").json()["state"] == "running"
    assert "AI review is still running" in client.get("/dashboard").text


def test_ai_review_is_shown_and_marked(ai_on, monkeypatch):
    monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps(NOTES))
    client = person("marked@example.com")
    page = upload(client).text
    assert "Your Python script is the strongest line." in page and "Learn Power BI." in page
    assert '<span class="tag-ai">AI</span> Says nothing about the result.' in page
    assert client.get("/review/status").json() == {"state": "done", "seconds": 0}


def test_same_resume_is_sent_to_the_ai_once(ai_on, monkeypatch):
    calls = []
    monkeypatch.setattr(ai, "_ask", lambda m, **_: calls.append(m) or json.dumps(NOTES))
    client = person("once@example.com")
    assert "Says nothing about the result." in upload(client).text
    assert "Says nothing about the result." in upload(client).text and len(calls) == 1
    client.post("/review/ai")
    assert len(calls) == 1
    upload(client, role="ML engineer")
    assert len(calls) == 2


def test_failed_review_can_be_tried_again(ai_on, monkeypatch):
    def broken(messages, **_):
        raise ai.AIError("The AI service took too long to answer.")

    monkeypatch.setattr(ai, "_ask", broken)
    client = person("again@example.com")
    page = upload(client).text
    assert "The AI review did not finish." in page and "took too long" in page and "Resume score" in page
    monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps(NOTES))
    assert "Says nothing about the result." in client.post("/review/ai").text


def test_unexpected_error_in_the_background_is_reported(ai_on, monkeypatch):
    monkeypatch.setattr(ai, "_ask", lambda m, **_: 1 / 0)
    assert "Something went wrong during the AI review." in upload(person("bg@example.com")).text


def test_old_or_interrupted_reviews(ai_on, monkeypatch):
    monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps(NOTES))
    client = person("old@example.com")
    upload(client)
    me = user_id("old@example.com")
    db.start_review(me, "newer", time.time())
    assert not db.finish_review(me, "older", "done", "", "{}")  # an old answer cannot replace a newer request
    assert reviewer.status(me)["state"] == "running"
    db.start_review(me, "newer", time.time() - reviewer.STALE - 1)
    assert "interrupted" in client.get("/review").text


def test_ai_notes_never_replace_an_edit():
    lines = analyzer.add_rule_notes(reader.split_lines("\n".join(RESUME)))
    result = ai.read_review(json.dumps(NOTES), lines)
    lines[6].update(original=lines[6]["text"], text="Built a weekly report used by 12 managers.")
    assert "ai" not in ai.add_review_notes(lines, result)[6]["note"]


def test_made_up_facts_are_refused():
    lines = analyzer.add_rule_notes(reader.split_lines("\n".join(RESUME)))
    # A made-up number, a tool from another line, two results nobody mentioned, a weak start, "every month", and another weak start.
    for rewrite in ("Made 40 reports for the sales team.", "Made Python reports for the sales team.", "Made reports, improving sales.", "Made reports for the sales team, highlighting trends.", "Responsible for making reports for the sales team, used to [decision].", "Made reports for the sales team every month.", "Helped make reports for the sales team on [topics]."):
        item = {"line": 6, "note": "Weak.", "rewrite": rewrite}
        result = ai.read_review(json.dumps({"notes": [item]}), lines)
        note = ai.add_review_notes(json.loads(json.dumps(lines)), result)[6]["note"]
        assert note["note"] == "Weak." and note["rewrite"] == lines[6]["note"]["rewrite"] != rewrite


def test_blanks_may_have_a_unit_but_no_example_number():
    lines = analyzer.add_rule_notes(reader.split_lines("\n".join(RESUME)))
    for rewrite, shown in (
        ("Made [number] reports a month for the sales team, used to [decision].", "Made [number] reports a month for the sales team, used to [decision]."),
        ("Made reports for the sales team, with [result, e.g., 10% more sales].", "Made reports for the sales team, with [result]."),
        ("Made reports for the sales team on [topics, e.g., weekly sales].", "Made reports for the sales team on [topics, for example weekly sales]."),
    ):
        item = {"line": 6, "note": "Weak.", "rewrite": rewrite}
        assert ai.read_review(json.dumps({"notes": [item]}), lines)["notes"][0]["rewrite"] == shown


def test_contact_details_are_not_sent_to_the_ai():
    lines = reader.split_lines("\n".join(RESUME))
    sent = json.dumps(ai.review_messages(lines, "Data analyst", "Mail hr@example.com or call +91 98765 43210"))
    assert "example.com" not in sent and "98765" not in sent and "Responsible for making reports" in sent


# --- The coach ---


def ask(client, question, **data):
    return client.post("/coach", data={"question": question, **data}).text


def test_coach_gets_the_resume_and_the_conversation(ai_on, monkeypatch):
    monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps(NOTES))
    client = person("talk@example.com")
    upload(client, job_post="We need Tableau.")
    sent = []
    monkeypatch.setattr(ai, "_ask", lambda m, **_: sent.append(m) or f"Answer {len(sent)}")
    page = ask(client, "Tell me about my internship")
    assert '<span class="from">AI Coach</span>Answer 1' in page and "Built-in tip" not in page
    ask(client, "How can I improve it?")
    system = sent[1][0]["content"]
    for part in ("Cut weekly reporting from 6 hours", "SCORE: ", "Power BI", "We need Tableau.", "WEAK LINES FOUND\n- "):
        assert part in system
    assert "98765" not in system
    assert [(m["role"], m["content"]) for m in sent[1][1:]] == [
        ("user", "Tell me about my internship"), ("assistant", "Answer 1"), ("user", "How can I improve it?"),
    ]


def test_coach_error_is_never_shown_as_an_ai_answer(ai_on, monkeypatch):
    monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps(NOTES))
    client = person("error@example.com")
    upload(client)

    def broken(messages, **_):
        raise ai.AIError

    monkeypatch.setattr(ai, "_ask", broken)
    page = ask(client, "Explain my Bennett Coleman line")
    assert "The AI Coach could not answer." in page and "Ask again" in page
    assert '<span class="from">' not in page  # no made-up reply for a question the tips cannot answer
    page = ask(client, "Which skill should I learn next?")
    assert "Built-in tip, not from the AI" in page and '<span class="from">AI Coach</span>' not in page
    sent = []
    monkeypatch.setattr(ai, "_ask", lambda m, **_: sent.append(m) or "Learn SQL joins.")
    page = ask(client, "Which skill should I learn next?", retry=1)
    assert page.count('class="msg me"') == 2 and "Learn SQL joins." in page and "Built-in tip" not in page
    assert [m["role"] for m in sent[0]] == ["system", "user", "user"]  # errors and tips are not sent as AI words
    assert 'class="msg' not in client.post("/coach/clear").text


def test_answers_saved_by_the_old_version_are_not_called_ai():
    client = person("legacy@example.com")
    upload(client)
    me = user_id("legacy@example.com")
    for text in ("The AI service did not answer. This is the basic answer for now.\n\nThis line", "Something else"):
        db.run("INSERT INTO messages (user_id, who, text) VALUES (?, 'coach', ?)", me, text)
    page = client.get("/coach").text
    assert "Built-in tip, not from the AI" in page and "Earlier answer" in page and '"from">AI Coach' not in page


def test_made_up_facts_in_suggested_wording_become_blanks(ai_on, monkeypatch):
    monkeypatch.setattr(ai, "_ask", lambda m, **_: json.dumps(NOTES))
    client = person("numbers@example.com")
    upload(client)
    reply = 'Spend 30 minutes on this: "Cut reporting from 6 hours to 40 minutes for 25+ stores and 1,200 users, 7 days a week."'
    monkeypatch.setattr(ai, "_ask", lambda m, **_: reply)
    page = ask(client, "Rewrite my second point. It ran 7 days a week.")
    assert "Spend 30 minutes" in page and "from 6 hours to 40 minutes" in page and "7 days a week.&#34;" in page
    assert "for [number] stores and [number] users" in page and "Fill in the parts in [brackets]" in page


def test_made_up_results_in_suggested_points_become_blanks():
    known = "Built a dashboard in React, saving time. Cut reporting to 40 minutes."
    for line, wanted in (
        ("- Built a dashboard in React, enabling real-time data access.", "- Built a dashboard in React, [what changed because of it]."),
        ("- Built a dashboard in React, saving time.", "- Built a dashboard in React, saving time."),
        ("- Tested 15 endpoints.", "- Tested [number] endpoints."),
        ("- Ask how many people used it, including editors.", "- Ask how many people used it, including editors."),
        ("Aim for 3 to 5 points.", "Aim for 3 to 5 points."),
        ('"Made reports in Python, cutting the time to 40 minutes."', '"Made reports in Python, cutting the time to 40 minutes."'),
        ('"Tested the API before release to ensure data integrity."', '"Tested the API before release, [what changed because of it]."'),
        ('Use "Built" here, not "Helped", because it names your work, making it clear.', 'Use "Built" here, not "Helped", because it names your work, making it clear.'),
    ):
        assert ai.keep_wording_true(line, known) == wanted


def test_chat_text_has_no_markdown():
    assert ai._plain("## Plan\n---\n**Start** with `SQL`, *then* rest.\n- One") == "Plan\nStart with SQL, then rest.\n- One"


def test_line_numbers_from_the_request_become_the_words_of_the_line():
    lines = reader.split_lines("\n".join(RESUME))
    duty, script = "“Responsible for making reports for the sales team”", "“Cut weekly reporting from 6 hours to…”"
    data = {
        "overview": "The report (line 7) is strong.",
        "steps": ["Rewrite line 6 to show a result.", "Line 7 is strong, so move it up.", "Compare lines 6 and 7.", "Cut the line to 10 words, like line 99."],
        "notes": [{"line": 6, "note": "Weak (line 6).", "missing": "Line 6 shows a duty."}],
    }
    result = ai.read_review(json.dumps(data), lines)
    assert result["overview"] == f"The report ({script}) is strong."
    assert result["steps"] == [
        f"Rewrite the line {duty} to show a result.",
        f"The line {script} is strong, so move it up.",
        f"Compare the lines {duty} and {script}.",
        "Cut the line to 10 words, like that line.",
    ]
    assert result["notes"][0]["note"] == "Weak." and result["notes"][0]["missing"] == "This line shows a duty."
    lines[6]["text"] = "Operated packing line 4."  # here "line 4" is a fact from the resume
    assert ai.read_review(json.dumps(data | {"steps": ["Say how fast line 4 ran."]}), lines)["steps"] == ["Say how fast line 4 ran."]


# --- Talking to the AI service ---


@pytest.fixture
def service(ai_on, monkeypatch):
    """Answers requests from a list, and records what was sent."""
    monkeypatch.setattr(config, "AI_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    replies, sent = [], []

    def post(url, **kw):
        sent.append(kw["json"])
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply[0], json=reply[1], request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    return replies, sent


def said(text, finish="stop"):
    return 200, {"choices": [{"message": {"content": text}, "finish_reason": finish}]}


def failed(code, message, status=None):
    return status or code, {"error": {"code": code, "message": message}}


def test_hidden_reasoning_is_turned_off(service):
    """It used up all 8000 tokens on a live review and left the answer empty."""
    replies, sent = service
    replies.append(said("hi"))
    assert ai._ask([]) == "hi"
    assert sent[0]["reasoning"] == {"enabled": False} and sent[0]["max_tokens"] <= 2000


@pytest.mark.parametrize(
    "answers,message,requests",
    [
        ([said("", "length")], "stopped before it wrote an answer", 1),
        ([said(None)] * 2, "did not answer", 2),  # models can answer with nothing while they start up
        ([(200, {"unexpected": 1})], "did not answer", 1),
        ([failed(429, "Rate limit exceeded: free-models-per-day")], "free AI requests are used up", 1),
        ([failed(429, "Rate limit exceeded: free-models-per-min")], "busy or your limit", 1),
        ([failed(401, "No auth credentials found")], "key was not accepted", 1),
        ([failed(502, "Provider returned error", 200)] * 2, "had a problem", 2),
        ([failed(503, "No provider")] * 2, "had a problem", 2),
        ([httpx.ConnectError("no network")] * 2, "did not answer", 2),
        ([httpx.ReadTimeout("slow")], "took too long", 1),
    ],
)
def test_each_failure_has_a_clear_message(service, answers, message, requests):
    replies, sent = service
    replies += answers
    with pytest.raises(ai.AIError, match=message):
        ai._ask([])
    assert len(sent) == requests


def test_a_review_gets_room_to_finish_and_no_thinking(service):
    """The model ignored a limit on its thinking, so the thinking used the room of the answer and cut it off."""
    replies, sent = service
    replies.append(said(json.dumps(NOTES)))
    assert "Says nothing about the result." in upload(person("room@example.com")).text
    assert sent[0]["reasoning"] == {"enabled": False} and sent[0]["max_tokens"] == ai.REVIEW_TOKENS >= 3 * ai.MAX_TOKENS
    assert reviewer.STALE > ai.REVIEW_TIME  # a slow review is not called interrupted


def test_one_note_for_each_line():
    lines = reader.split_lines("\n".join(RESUME))
    notes = [{"line": 7, "note": "Weak."}, {"line": 7, "note": "Strong!", "good": True}]
    assert [n["note"] for n in ai.read_review(json.dumps({"notes": notes}), lines)["notes"]] == ["Weak."]


def test_short_faults_get_one_more_try(service):
    replies, sent = service
    replies += [failed(502, "Provider returned error"), said("second time")]
    assert ai._ask([]) == "second time"
    replies += [failed(400, "Reasoning is mandatory for this endpoint and cannot be disabled."), said("thought first")]
    assert ai._ask([]) == "thought first" and "reasoning" not in sent[-1]


def test_a_request_has_a_time_limit(ai_on, monkeypatch):
    monkeypatch.setattr(ai, "TIME_LIMIT", 0)
    monkeypatch.setattr(httpx, "post", lambda url, **kw: time.sleep(1.5))
    with pytest.raises(ai.AIError, match="took too long"):
        ai._ask([])


def test_problems_are_logged_without_the_key(service, caplog, monkeypatch):
    monkeypatch.setattr(config, "AI_API_KEY", "sk-or-secret")
    monkeypatch.setattr(logging.getLogger("resumetick"), "propagate", True)
    service[0].append(failed(401, "Bad key sk-or-secret"))
    with pytest.raises(ai.AIError):
        ai._ask([])
    assert "401" in caplog.text and "[key]" in caplog.text and "sk-or-secret" not in caplog.text


# --- An existing database keeps working ---


@pytest.mark.skipif(db.IS_POSTGRES, reason="checks the local database file")
def test_a_database_from_the_old_version_is_kept(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    for table in db.SQLITE_SCHEMA[:4]:
        con.execute(table)
    con.execute("INSERT INTO users (name, email, password) VALUES ('Old', 'old@x.co', 'x')")
    con.execute("INSERT INTO resumes VALUES (1, 'cv.pdf', 'Data analyst', '', '[]')")
    con.commit()
    con.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init()
    assert db.get_resume(1)["filename"] == "cv.pdf" and list(db.get_history(1)) == []
    assert reviewer.status(1)["state"] == "off"


def test_pdf_and_word_give_the_same_analysis():
    assert reader.split_lines(reader.read_file("cv.docx", docx())) == reader.split_lines("\n".join(RESUME))
