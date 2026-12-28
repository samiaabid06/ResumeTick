"""Runs before every test file, so no test can reach your real data, a hosted database or a real AI key."""

import os
import tempfile
from pathlib import Path

os.environ["STORAGE_DIR"] = tempfile.mkdtemp()
os.environ["AI_API_KEY"] = ""
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", "")

import httpx
import pytest

from app import config

if config.STORAGE == Path(__file__).resolve().parent.parent / "storage" or config.AI_API_KEY:
    pytest.exit("Stopped: the tests would use your real data or AI key.", returncode=1)


@pytest.fixture(autouse=True)
def no_real_ai_calls(monkeypatch):
    """A test that forgets to fake the AI fails here, instead of using your daily requests."""

    def refuse(url, **kw):
        raise AssertionError(f"A test tried to call {url}")

    monkeypatch.setattr(httpx, "post", refuse)
