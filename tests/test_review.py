"""The AI review from request to page, and the advice on each card. The AI service is always faked here."""

import html
import json
import logging
import random
import re
import time
from collections import Counter
from pathlib import Path

import httpx
import pytest

from app import db
from app.services import ai, analyzer, feedback, reader, review_json, reviewer
from app.web import show_blanks
from test_app import RESUME, ai_on, docx, person, upload  # noqa: F401
from test_journey import failed, said, service, user_id  # noqa: F401

PARTS = ("note", "missing", "add", "rewrite", "plain")
HEADINGS = ["Original bullet", "What’s missing", "What you can add", "Suggested rewrite", "If you have no numbers"]
SUMMARY = {
    "line": 3,
    "good": False,
    "note": "AI: could describe anyone",
    "missing": "AI: a recruiter cannot tell which role you want.",
    "add": ["AI: Which role do you want?", "AI: Which tools do you know best?"],
    "rewrite": "Computer Science [student or graduate] with Python and SQL, looking for a data analyst role. "
    "Cut weekly reporting from 6 hours to 40 minutes with a Python script.",
    "plain": "Computer Science [student or graduate] with Python and SQL, looking for a data analyst role in [field you like].",
}
DUTY = {
    "line": 6,
    "good": False,
    "note": "AI: shows a duty, not what came of it",
    "missing": "AI: a recruiter cannot tell what the sales team did with the reports.",
    "add": ["AI: What did the reports show?", "AI: Who read them first?", "AI: Which decision did they support?"],
    "rewrite": "Made [number] reports for the sales team, used to [decision they supported].",
    "plain": "Made reports for the sales team on [topics], so that they could [what they did next].",
}
ANSWER = {"overview": "Your Python script is the strongest line.", "steps": ["Add a link to your work."], "notes": [SUMMARY, DUTY]}
WHOLE = json.dumps(ANSWER)


def address(name):
    return re.sub(r"\W+", ".", name.lower()) + "@example.com"


def saved_lines(email):
    return db.get_resume(user_id(email))["lines"]


def built_in():
    return analyzer.add_rule_notes(reader.split_lines("\n".join(RESUME)), "Data analyst")


def card(page, i):
    """The HTML of one card."""
    start = page.index(f'id="line-{i}"')
    return page[start : page.index("</section>", start)]


# --- Answers that cannot be used: the score stays, the reason is shown, and a second try works ---


def thought(finish):
    message = {"content": None, "reasoning": "Line 6 says reports, so"}
    return 200, {"choices": [{"message": message, "finish_reason": finish}], "usage": {"completion_tokens": 3000}}


AT_THE_START, IN_FIRST_NOTE = WHOLE[:30], WHOLE[: WHOLE.index("AI: Which tools")]
UNUSABLE = {
    "empty answer": ([said(None), said("")], "The AI service did not answer."),
    "thinking without an answer": ([thought("stop")] * 2, "The AI service did not answer."),
    "thinking used all the room": ([thought("length")], "stopped before it wrote an answer"),
    # What happened on 28 December 2026: HTTP 200 and some text, but finish_reason "length" before any part was complete.
    "cut off at the start": ([said(AT_THE_START, "length")], "ran out of room before it finished"),
    "thinking written as the answer": ([said("Let me look at line 6. It says reports. " * 90, "length")], "ran out of room before it finished"),
    "not JSON": ([said("Your resume looks great!")], "could not be read"),
    "broken JSON": ([said(AT_THE_START)], "could not be read"),
    "only the example": ([said(json.dumps({"overview": "...", "steps": ["..."], "notes": [{"line": 3, "note": "..."}]}))], "could not be read"),
    "timeout": ([httpx.ReadTimeout("slow")], "took too long"),
    "daily limit": ([failed(429, "Rate limit exceeded: free-models-per-day")], "free AI requests are used up"),
    "busy": ([failed(429, "Provider returned error")], "busy or your limit is used up"),
    "server fault": ([failed(503, "No provider")] * 2, "The AI service had a problem."),
    "server fault inside a 200": ([failed(502, "Provider returned error", 200)] * 2, "The AI service had a problem."),
    "stopped with an error": ([said("Your", "error")] * 2, "The AI service had a problem."),
    "blocked": ([said("", "content_filter")], "blocked this answer"),
    "unknown shape": ([(200, {"unexpected": 1})], "The AI service did not answer."),
    "no choices": ([(200, {"choices": []})], "The AI service did not answer."),
    "a list": ([(200, ["x"])], "The AI service did not answer."),
}


@pytest.mark.parametrize("name", UNUSABLE)
def test_a_failed_review_says_why_and_can_be_tried_again(service, name):
    replies, (answers, message) = service[0], UNUSABLE[name]
    replies += answers
    client = person(address(name))
    page = upload(client).text
    assert not replies  # and only an empty answer or a server fault was asked for twice
    assert client.get("/review/status").json()["state"] == "failed"
    assert "<b>The AI review did not finish.</b>" in page and message in page and "Try the AI review again" in page
    assert "Resume score" in page and "built-in guidance, not from the AI" in page and "tag-ai" not in page
    assert saved_lines(address(name)) == built_in()  # the finished analysis is untouched
    assert message in client.get("/dashboard").text
    replies.append(said(WHOLE))
    page = client.post("/review/ai").text
    assert DUTY["missing"] in card(page, 6) and "did not finish" not in page


# --- Answers that can be used, in every form that models send ---

USABLE = {
    "plain": WHOLE,
    "code fence": f"```json\n{json.dumps(ANSWER, indent=2)}\n```",
    "words around it": f"Here is the review you asked for:\n{WHOLE}\nGood luck!",
    "a comma too many": WHOLE[:-2] + ",]}",
    "full stops for commas": WHOLE.replace('", "', '". "'),
    "commas missing": WHOLE.replace('", "', '" "').replace('"], ', '"] ').replace('}, ', '} '),
    "brackets missing at the end": WHOLE[:-2],
    "a part nobody asked for": WHOLE.replace('"missing"', '"severity": "high". "missing"'),
    "a line break in the text": WHOLE.replace("Your Python", "Your\nPython"),
    "text in parts": [{"type": "text", "text": WHOLE[:90]}, {"type": "text", "text": WHOLE[90:]}],
    "thinking first": f"<think>Line 6 {{is}} weak.</think>{WHOLE}",
    "the example first": json.dumps({"overview": "...", "steps": ["..."], "notes": [ai.EXAMPLE]}) + "\n\n" + WHOLE,
    "line number as text": WHOLE.replace('"line": 6', '"line": "line 6"'),
    "only the notes": json.dumps(ANSWER["notes"]),
}


@pytest.mark.parametrize("name", USABLE)
def test_a_readable_answer_is_saved_and_shown(service, name):
    replies, sent = service
    replies.append(said(USABLE[name]))
    client = person("ok." + address(name))
    page = upload(client).text
    row = db.get_review(user_id("ok." + address(name)))
    assert row["state"] == "done" and row["message"] == "" and not json.loads(row["result"])["partial"] and len(sent) == 1
    lines = saved_lines("ok." + address(name))
    for note in (SUMMARY, DUTY):
        saved, shown = lines[note["line"]]["note"], card(page, note["line"])
        assert saved["ai"] and saved["builtin"] == [] and [saved[part] for part in PARTS] == [note[part] for part in PARTS]
        assert note["missing"] in shown and '<span class="tag-ai">AI</span>' in shown and "Built-in check" not in shown
    assert "did not finish" not in page and "was incomplete" not in page
    assert name == "only the notes" or ANSWER["overview"] in page and ANSWER["steps"][0] in page


REAL = json.loads((Path(__file__).parent / "real_answer.json").read_text(encoding="utf-8"))


def test_a_real_answer_with_mistakes_in_its_json_is_read_completely():
    real = REAL
    with pytest.raises(ValueError):
        json.loads(real["answer"])
    lines = analyzer.add_rule_notes(reader.split_lines(real["resume"]), real["role"])
    result = ai.read_review(real["answer"], lines)
    assert [note["line"] for note in result["notes"]] == [10, 11, 13, 14, 16, 17, 20, 21, 23, 24] and not result["partial"]
    for note in result["notes"]:
        assert note["missing"] and len(note["add"]) == 4 and feedback.PLACEHOLDER.search(note["rewrite"]), note
    said_to_person = " ".join([result["overview"], *result["steps"]])
    assert not re.search(r"\bline \d", said_to_person)
    assert "Rewrite the line “Responsible for making reports for the sales team” to include" in said_to_person


def test_damaged_punctuation_never_garbles_or_moves_a_text():
    """200 random mistakes in a real answer. What is shown must be the AI's own words, on the right line."""
    truth, _ = review_json.read(REAL["answer"], ai.EXAMPLE)
    clean = json.dumps({name: truth[name] for name in ("overview", "steps", "notes")}, ensure_ascii=False)
    outside, inside = [], False
    for at, mark in enumerate(clean):  # the punctuation around the texts, and not the brackets in "[number]"
        if mark == '"' and clean[at - 1] != "\\":
            inside = not inside
        elif inside or mark not in ",:[]{}":
            continue
        outside.append(at)
    notes, said, dice = {note["line"]: note for note in truth["notes"]}, lambda text: text.replace('"', ""), random.Random(28)
    for _ in range(200):
        at, wrong = dice.choice(outside), dice.choice(["", ".", ";", " ", '"', ",,", ". "])
        data, missing = review_json.read(clean[:at] + wrong + clean[at + 1 :], ai.EXAMPLE)
        assert missing or len(data["notes"]) == 10 and data["overview"], (at, wrong)
        for note in data["notes"]:
            for part in ("note", "missing", "rewrite", "plain"):
                assert said(note.get(part) or "") in ("", notes[int(note["line"])][part]), (at, wrong)
            assert {said(ask) for ask in note.get("add") or []} <= set(notes[int(note["line"])]["add"]), (at, wrong)


def test_a_note_about_another_line_is_left_out():
    lines = analyzer.add_rule_notes(reader.split_lines(REAL["resume"]), REAL["role"])
    notes = json.loads(json.dumps(review_json.read(REAL["answer"], ai.EXAMPLE)[0]["notes"]))
    notes[0]["line"], notes[1]["line"] = notes[1]["line"], notes[0]["line"]  # the model mixed up two line numbers
    kept = ai.read_review(json.dumps({"overview": "Fine.", "steps": [], "notes": notes}), lines)["notes"]
    assert [note["line"] for note in kept] == [13, 14, 16, 17, 20, 21, 23, 24]
    # But a line that is fine comes with empty wording, and other words for the same work are no mix-up.
    fine = {"line": 11, "good": True, "note": "Clear", "missing": "", "add": [], "rewrite": "", "plain": ""}
    other_words = notes[7] | {"rewrite": "Answered [number] customers a week.", "plain": "Answered customers by [phone or email]."}
    kept = ai.read_review(json.dumps({"overview": "Fine.", "steps": [], "notes": [fine, other_words]}), lines)["notes"]
    assert [note["line"] for note in kept] == [11, 21] and kept[1]["missing"] and not kept[1]["rewrite"]


def test_a_cut_off_answer_keeps_every_finished_part(service):
    replies, _ = service
    client = person("cut@example.com")
    replies.append(said(WHOLE[:-60], "length"))  # inside the last part of the last note
    page = upload(client).text
    assert "<b>The AI’s answer was incomplete.</b>" in page and ANSWER["overview"] in page
    assert SUMMARY["missing"] in card(page, 3) and DUTY["missing"] in card(page, 6)
    assert saved_lines("cut@example.com")[6]["note"]["builtin"] == ["plain"] and card(page, 6).count("Built-in check") == 1
    # A second try that fails does not lose what was there, also after an edit.
    client.post("/review/line/6", data={"text": "Made 12 reports for the sales team."})
    replies.append(failed(429, "Rate limit exceeded: free-models-per-day"))
    page = client.post("/review/ai").text
    assert "The last try did not work" in page and "used up" in page and SUMMARY["missing"] in card(page, 3)
    client.post("/review/line/6/undo")
    replies.append(said(WHOLE))
    page = client.post("/review/ai").text
    assert "was incomplete" not in page and DUTY["missing"] in card(page, 6)


@pytest.mark.parametrize("finish", ["length", "stop"])  # some services say "stop" although the answer was cut off
def test_an_answer_cut_off_in_the_first_note_keeps_the_overview(service, finish):
    service[0].append(said(IN_FIRST_NOTE, finish))
    page = upload(person(f"early.{finish}@example.com")).text
    assert "<b>The AI’s answer was incomplete.</b>" in page and "Try the AI review again" in page
    assert ANSWER["overview"] in page and ANSWER["steps"][0] in page and SUMMARY["missing"] in card(page, 3)
    assert SUMMARY["add"][0] not in page and card(page, 3).count("Built-in check") == 2  # the questions and the rewrite
    assert "tag-ai" not in card(page, 6)


@pytest.mark.parametrize("wrong", ["5", "true", "null", "[]", "{}", '["x"]', '{"a": 1}'])
def test_wrong_kinds_of_values_do_not_crash_the_reader(wrong):
    lines, top, note = built_in(), '"overview": "Fine.", "steps": ["Do it."]', json.dumps(DUTY)[:-1]
    for part in ("overview", "steps", "line", "note", "missing", "add", "rewrite"):
        field = f', "{part}": {wrong}'
        for end in ("}]}", "}"):  # valid JSON, and without its last brackets
            if part in ("overview", "steps"):
                answer = "{" + top + field + ', "notes": [' + note + end
            else:
                answer = "{" + top + ', "notes": [' + note + field + end
            result = ai.read_review(answer, lines)
            assert result["overview"] in ("Fine.", "") and all(isinstance(step, str) for step in result["steps"])


def test_a_note_that_only_has_a_title_when_the_answer_stops_is_left_out():
    answer = WHOLE[: WHOLE.index(', "missing": "AI: a recruiter cannot tell what the sales')]
    assert [note["line"] for note in ai.read_review(answer, built_in(), cut=True)["notes"]] == [3]


def test_quotes_inside_a_text_do_not_cost_a_note(service):
    service[0].append(said(WHOLE.replace("AI: shows a duty", 'AI: shows a "duty"')))  # not escaped, so the JSON is broken
    page = upload(person("quotes@example.com")).text
    assert SUMMARY["missing"] in card(page, 3) and DUTY["missing"] in card(page, 6) and "was incomplete" not in page
    assert saved_lines("quotes@example.com")[6]["note"]["note"] == 'AI: shows a "duty", not what came of it'


def test_notes_on_employers_and_degrees_are_ignored():
    notes = [DUTY | {"line": 5, "note": "Employer"}, DUTY | {"line": 11, "note": "Degree"}, DUTY]
    assert [n["line"] for n in ai.read_review(json.dumps({"notes": notes}), built_in())["notes"]] == [6]


def test_special_letters_survive_a_cut_off_answer():
    lines = built_in()
    answer = json.dumps(ANSWER | {"overview": "Don\u2019t hide your \u201cPython\u201d work.\nLead with it."})
    assert ai.read_review(answer[:-60], lines)["overview"] == "Don’t hide your “Python” work. Lead with it."


def test_an_old_ai_card_is_not_called_built_in(service):
    service[0].append(said(WHOLE))
    client = person("mixed@example.com")
    upload(client)
    db.start_review(user_id("mixed@example.com"), "newer", time.time() - reviewer.STALE - 1)  # stopped by a restart
    page = client.get("/review").text
    assert "interrupted" in page and "Cards marked AI come from an earlier review." in page and DUTY["missing"] in card(page, 6)


def test_the_result_and_its_notes_are_saved_together():
    client = person("together@example.com")
    upload(client)
    me, before = user_id("together@example.com"), saved_lines("together@example.com")
    db.start_review(me, "request", time.time())
    with pytest.raises(ZeroDivisionError):
        db.finish_review(me, "request", "done", "", "{}", lambda lines: 1 / 0)
    assert db.get_review(me)["state"] == "running" and saved_lines("together@example.com") == before


def test_the_log_shows_what_went_wrong_but_no_resume_text(service, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("resumetick"), "propagate", True)
    caplog.set_level(logging.INFO)
    service[0].append(said("Ananya, your PRIVATE words", "length"))
    client = person("log@example.com")
    upload(client)
    assert "finish=length" in caplog.text and "AI review was not usable: 0 notes" in caplog.text

    def crash(messages, lines):
        raise KeyError(lines[0]["text"])

    monkeypatch.setattr(ai, "review", crash)
    assert "Something went wrong during the AI review." in client.post("/review/ai").text
    assert "AI review crashed: KeyError" in caplog.text and "reviewer.py" in caplog.text
    assert not any(secret in caplog.text for secret in ("Ananya", "PRIVATE", "test-key"))


def test_the_ai_gets_the_section_the_job_and_the_checks():
    sent = ai.review_messages(built_in(), "Data analyst", "")[1]["content"]
    todo = sent.split("LINES TO IMPROVE")[2]
    assert "[Experience: Intern, Retail Company]\n6: Responsible for making reports for the sales team.\n" in todo
    assert "The app's check: Describes a duty, not an outcome." in todo
    assert "Results with numbers: " in sent and "Power BI" in sent and "7: [experience] Cut weekly reporting" in sent


def test_a_summary_may_use_the_resume_but_no_new_claims():
    lines = built_in()
    for rewrite, fine in (
        (SUMMARY["rewrite"], True),
        ("Data analyst fresher with Excel, Python and SQL, seeking a first role in [industry].", True),
        ("Raised sales by 40%.", False),  # both words are on the resume, but not together
        ("Fresher who raised sales with Python.", False),
        ("Fresher with Python and Tableau, looking for a data analyst role.", False),
        ("Fresher with 3 years of Python, looking for a data analyst role.", False),
    ):
        note = ai.read_review(json.dumps({"notes": [SUMMARY | {"rewrite": rewrite}]}), lines)["notes"][0]
        assert note["rewrite"] == (rewrite if fine else ""), rewrite


# --- The advice on each card ---

WEAK = """Responsible for making reports for the sales team.
Worked on internal dashboard using React and Node.js for the editorial team.
Cleaned customer data in Excel and SQL.
Helped in testing the API endpoints before release.
Managed social media accounts and created content for the company.
Handled customer queries.
Built a face recognition attendance app using Python and OpenCV.
Created a recommendation engine using collaborative filtering in scikit-learn.
Improved website performance.
Developed REST APIs for the booking website in Django.
Prepared invoices and checked vendor bills.
Screened candidates and scheduled interviews.
Conducted market research on local coffee shops.
Set up CI/CD pipelines with Docker and Jenkins.
Designed posters in Canva for college events.
We developed a mobile app for students.
Used Git for version control.
Attended workshop on machine learning.
Involved in backend development.
Worked with the marketing team.
Sold insurance policies to walk-in clients.
Performed data entry and maintained records.
Optimized SQL queries to improve performance.
Developed a tool to increase efficiency.
Prepared PowerPoint presentations for client meetings.
Automated attendance using Excel macros.
Fixed bugs and improved UI of the application.
Organized a blood donation camp.
Volunteered at an NGO for teaching kids.
Participated in the college hackathon.
Login and signup functionality with email verification.""".splitlines()


def advice(text, title="", role="Data analyst"):
    return analyzer.note_for({"text": text, "section": "experience", "kind": "bullet"}, title, feedback.About(role=role))


def test_the_original_is_shown_exactly_and_never_replaced(service):
    odd = "Managed R&D files, “daily” logs & <b>samples</b> for the lab"
    note = {"line": 6, "note": "AI: no result", "original_bullet": "CHANGED", "text": "CHANGED"}
    service[0].append(said(json.dumps({"overview": "Fine.", "notes": [note]})))
    client = person("exact@example.com")
    file = {"file": ("cv.docx", docx([*RESUME[:6], "* " + odd, *RESUME[8:]]))}
    page = client.post("/upload", data={"role": "Data analyst"}, files=file).text
    assert f'<div class="was"><h4>Original bullet</h4><p>{html.escape(odd, quote=False)}</p>' in card(page, 6)
    assert saved_lines("exact@example.com")[6]["text"] == odd and "CHANGED" not in page and "<b>samples" not in page


@pytest.mark.parametrize(
    "title,text,asked,never",
    [
        ("Marketing Intern", WEAK[4], ["How many social media accounts did you manage?", "Which platforms", "engagement"], ["revenue", "accuracy"]),
        ("Developer", WEAK[9], ["How many REST APIs did you develop?", "users or records", "faster, more reliable"], ["revenue", "sales", "followers"]),
        ("Support Associate", WEAK[5], ["How many customer queries did you handle", "satisfaction", "Which channels", "pass on"], ["revenue", "accuracy"]),
        ("Volunteer Teacher", "Taught mathematics to school students.", ["How many students", "marks, feedback"], ["revenue", "users"]),
        ("Accounts Assistant", WEAK[10], ["How many invoices did you prepare each month?", "mistakes"], ["users", "followers"]),
        ("Final Year Project", WEAK[6], ["accuracy", "train and test"], ["revenue", "followers"]),
    ],
)
def test_the_questions_fit_the_work(title, text, asked, never):
    note = advice(text, title, "Full stack developer")
    questions = " ".join(note["add"])
    assert 3 <= len(note["add"]) <= 5 and all(words in questions for words in asked)
    everything = " ".join([note["missing"], questions, note["rewrite"], note["plain"]]).lower()
    assert not any(word in everything for word in never)


def test_the_problem_is_explained_with_the_words_of_the_line():
    assert advice(WEAK[2])["missing"] == (
        "You say you cleaned customer data in Excel and SQL, but not how much there was, what you had to fix or who used it afterwards."
    )
    assert "your responsibility but does not explain the outcome" in advice(WEAK[0])["missing"]
    assert "your individual contribution is missing" in advice(WEAK[1])["missing"]
    assert "its actual use is unclear" in advice(WEAK[16])["missing"]
    assert "“increase efficiency”" in advice(WEAK[23])["missing"]


def test_a_rewrite_starts_with_the_action():
    assert advice(WEAK[4])["rewrite"] == (
        "Managed [number] social media accounts and created [number] pieces of content for the company, "
        "contributing to [specific result, such as reach or engagement]."
    )
    for line, start in (
        (WEAK[0], "Made [number] reports for the sales team, "),
        (WEAK[3], "Tested [which part] of the API endpoints before release, "),
        (WEAK[13], "Set up [number] CI/CD pipelines with Docker and Jenkins, "),
        ("Duties included answering calls and updating records.", "Answered [number] calls and updated [number] records, "),
    ):
        assert advice(line)["rewrite"].startswith(start)


def test_built_in_wording_never_adds_a_fact():
    for section in ("experience", "projects"):
        about = feedback.About(role="Data analyst", listed=["Excel", "SQL"])
        for text in WEAK:
            note = analyzer.note_for({"text": text, "section": section, "kind": "bullet"}, "Attendance System", about)
            assert not note["good"] and note["missing"] and 3 <= len(note["add"]) <= 5, text
            for wording in (note["rewrite"], note["plain"]):
                assert feedback.PLACEHOLDER.search(wording) and not feedback.WEAK_START.match(wording), wording
                added = ai.invents_number, ai.invents_skill, ai.invents_result
                assert not any(check(text, wording) for check in added), wording
            assert "[number" not in note["plain"], text  # this version is for people without numbers


def test_lines_with_proof_are_left_alone():
    for text in ("Cut weekly reporting from 6 hours to 40 minutes.", "Built a dashboard that replaced the weekly Excel report."):
        assert advice(text)["good"]


def test_advice_is_not_the_same_for_every_line():
    lines = reader.split_lines("Experience\nIntern, Retail Company\n" + "\n".join("* " + text for text in WEAK))
    notes = [line["note"] for line in analyzer.add_rule_notes(lines, "Data analyst") if line.get("note")]
    assert len(notes) == len(WEAK) == len({n["missing"] for n in notes}) == len({n["rewrite"] for n in notes})
    assert max(Counter(ask for n in notes[:15] for ask in n["add"]).values()) <= 2


def test_filler_words_get_a_card_too():
    lines = built_in()
    about_me, skills = lines[3]["note"], lines[9]["note"]
    assert "“Hard working” could describe anyone" == about_me["note"] and "Data analyst role" in about_me["rewrite"]
    assert "from 6 hours to 40 minutes" in about_me["rewrite"]  # their own best line
    assert skills["rewrite"] == "Excel, Python, SQL, JavaScript" and len(skills["add"]) >= 3


def test_ai_and_built_in_cards_have_the_same_parts(service):
    service[0].append(said(json.dumps({"overview": "Fine.", "notes": [{"line": 6, "note": "AI: no result", "missing": "AI: what came of it?"}]})))
    page = upload(person("parts@example.com")).text
    with_ai, basic = saved_lines("parts@example.com")[6]["note"], built_in()[6]["note"]
    assert set(with_ai) - {"ai", "builtin"} == set(basic) == {*PARTS, "good", "kind"}
    # The AI left three parts out. The built-in ones are used, and each says so.
    assert with_ai["builtin"] == ["add", "rewrite", "plain"] and card(page, 6).count("Built-in check") == 3
    find = lambda text: re.findall(r"<h4>([^<]+?) *<", text)
    assert find(card(page, 6)) == HEADINGS
    client = person("parts.basic@example.com")
    service[0].append(failed(401, "No auth credentials found"))
    assert find(card(upload(client).text, 6)) == HEADINGS


def test_without_an_ai_key_every_weak_line_still_gets_a_card():
    page = upload(person("nokey@example.com")).text
    for i in (3, 6, 9):
        assert "Built-in check" in card(page, i) and all(f"<h4>{h}" in card(page, i) for h in HEADINGS[1:4])
    assert "tag-ai" not in page and "come from fixed rules in ResumeTick, not from the AI" in page


def test_placeholders_are_marked_and_explained():
    assert show_blanks("Made [number] of <b>") == 'Made <span class="blank">[number]</span> of &lt;b&gt;'
    page = card(upload(person("blanks@example.com")).text, 6)
    assert '<span class="blank">[number]</span> reports' in page
    assert "Replace the bracketed placeholders with your actual achievements. Do not use numbers you cannot verify." in page


def test_copy_buttons_hold_the_text_that_is_shown():
    page = card(upload(person("copy@example.com")).text, 6)
    note = built_in()[6]["note"]
    assert [html.unescape(text) for text in re.findall(r'data-copy="([^"]+)"', page)] == [note["rewrite"], note["plain"]]
    assert "Copy suggested rewrite</button>" in page and "Copy this version</button>" in page


def test_editing_a_rewrite_keeps_the_original():
    client = person("draft@example.com")
    page = card(upload(client).text, 6)
    before = saved_lines("draft@example.com")
    assert html.escape(before[6]["note"]["rewrite"]) + "</textarea>" in page  # the rewrite is ready to edit
    assert "Not saved yet. Replace [number]" in client.post("/review/line/6", data={"text": "Made [number] reports."}).text
    assert saved_lines("draft@example.com") == before
    page = card(client.post("/review/line/6", data={"text": "Made 12 reports for the sales team."}).text, 6)
    after = saved_lines("draft@example.com")
    assert after[6]["original"] == before[6]["text"] and after[6]["text"] == "Made 12 reports for the sales team."
    assert before[6]["text"] in page and after[6]["text"] in page and "Your edit" in page and "tag-ai" not in page
    assert after[:6] + after[7:] == before[:6] + before[7:]
    client.post("/review/line/6/undo")
    assert saved_lines("draft@example.com") == before


def test_notes_from_the_old_version_get_the_new_card():
    client = person("older@example.com")
    upload(client)
    lines = saved_lines("older@example.com")
    lines[3]["note"] = {"note": "“Hard working” could describe anyone.", "rewrite": "", "good": False}
    lines[6]["note"] = {"note": "AI: no result.", "rewrite": "Made reports, [result]", "good": False, "ai": True}
    db.run("UPDATE resumes SET lines = ? WHERE user_id = ?", json.dumps(lines), user_id("older@example.com"))
    page = client.get("/review").text
    assert "What you can add" in card(page, 3) and "tag-ai" not in card(page, 3)
    old = card(page, 6)
    assert "AI: no result." in old and "Made reports, " in old and "tag-ai" in old
    assert old.count("Built-in check") == 3  # what is missing, what to add, and the version without numbers
