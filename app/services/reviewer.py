"""Runs the AI review in the background, so the basic review can be shown at once."""

import hashlib
import json
import logging
import time
import traceback

from .. import config, db
from . import ai

log = logging.getLogger("resumetick.ai")
STALE = ai.REVIEW_TIME + 30  # a review still "running" after this was interrupted, e.g. by a restart


def start(user_id: int, resume: dict, tasks, again=False) -> None:
    """Begin an AI review of this resume, unless the same one is already done or running.

    With again, a review whose answer was cut off is asked for once more.
    """
    if not ai.enabled():
        db.delete_review(user_id)
        return
    messages = ai.review_messages(resume["lines"], resume["role"], resume["job_post"])
    request = hashlib.sha256(json.dumps([config.AI_MODEL, messages]).encode()).hexdigest()
    last, earlier = db.get_review(user_id), ""
    same = last and last["request"] == request  # same resume, role and job post
    if same and last["state"] == "running" and not _stale(last):
        return
    if last and last["state"] == "done" and (same or again):
        result = json.loads(last["result"])
        if same and not (again and result.get("partial")):  # reuse the answer
            db.change_lines(user_id, lambda lines: ai.add_review_notes(lines, result))
            return
        earlier = last["result"] if result.get("partial") else ""
    db.start_review(user_id, request, time.time())
    tasks.add_task(_run, user_id, request, messages, resume["lines"], earlier)


def _run(user_id, request, messages, lines, earlier=""):
    """The score and the built-in notes are already saved. A failure here only changes the state of the AI review."""
    try:
        result = ai.review(messages, lines)
        # Does nothing when a newer upload replaced this one, so its notes no longer belong here.
        db.finish_review(user_id, request, "done", "", json.dumps(result), lambda now: ai.add_review_notes(now, result))
        return
    except ai.AIError as err:
        message = str(err)
    except Exception as err:
        # The place and kind of the error, without its message, which could hold resume text.
        log.error("AI review crashed: %s\n%s", type(err).__name__, "".join(traceback.format_tb(err.__traceback__)))
        message = "Something went wrong during the AI review."
    # An earlier answer that was only partly complete is better than none, so a failed second try keeps it.
    db.finish_review(user_id, request, "done" if earlier else "failed", message, earlier)


def _stale(row) -> bool:
    return time.time() - row["started"] > STALE


def status(user_id: int) -> dict:
    """What to tell the person: off, none, running, done or failed."""
    row = db.get_review(user_id)
    if not ai.enabled() and not (row and row["state"] == "done"):
        return {"state": "off"}
    if not row:
        return {"state": "none"}
    if row["state"] == "running":
        if _stale(row):
            return {"state": "failed", "message": "The AI review was interrupted."}
        return {"state": "running", "seconds": max(0, int(time.time() - row["started"]))}
    if row["state"] == "failed":
        return {"state": "failed", "message": row["message"]}
    result = json.loads(row["result"])
    return {
        "state": "done",
        "overview": result["overview"],
        "steps": result["steps"],
        "partial": bool(result.get("partial")),
        "message": row["message"],  # why a second try did not work
    }
