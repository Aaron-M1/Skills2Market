import os
import sys
import tempfile
from pathlib import Path

import pytest

# Before anything reads it: tests never see the folder of the person running them.
os.environ["SKILLS2MARKET_DATA"] = tempfile.mkdtemp(prefix="skills2market-tests-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from skills2market.config import Candidate  # noqa: E402

PEOPLE = Path(__file__).resolve().parent / "people"      # made-up students


@pytest.fixture
def candidate():
    return Candidate.load(PEOPLE / "jordan_example.yaml")


@pytest.fixture(autouse=True)
def no_saved_key(monkeypatch):
    """Tests never read the real Windows Credential Manager."""
    from skills2market import claude
    monkeypatch.setattr(claude, "saved_key", lambda: "")
