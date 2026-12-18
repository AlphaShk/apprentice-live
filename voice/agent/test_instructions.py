"""The agents' instructions say the rules the issue asks for, and no file holds a secret."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _read(name: str) -> str:
    # One line per paragraph, so a rule may wrap anywhere in the file.
    return " ".join((HERE / "instructions" / name).read_text(encoding="utf-8").split())


EXPERT = _read("expert.md")
SUBMITTER = _read("submitter.md")
BOTH = {"expert": EXPERT, "submitter": SUBMITTER}


@pytest.mark.parametrize("route", sorted(BOTH))
def test_the_shared_rules(route):
    text = BOTH[route]
    assert "The application says, translated:" in text
    assert "I will leave it in the review queue." in text
    assert "Read the" in text and "wait for a yes" in text  # read back, then wait
    assert "Never name a control" in text
    assert 'unless the answer\'s status is "ok"' in text
    assert "Hello, this is the invoice assistant. <n> invoices" in text


def test_the_expert_asks_always_only_when_allowed():
    assert "Only if may_always is true" in EXPERT
    assert "Should I always answer this way?" in EXPERT
    assert "never offer it" in EXPERT


def test_the_submitter_reads_values_back_and_checks_first():
    assert "groups of four" in SUBMITTER
    assert "character by character" in SUBMITTER
    assert "check_value" in SUBMITTER and "before decide" in SUBMITTER
    assert "always false" in SUBMITTER


FILES = [HERE / "agents.py", HERE / "tools.py", HERE / "instructions" / "expert.md",
         HERE / "instructions" / "submitter.md"]


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_no_key_url_or_phone_number(path):
    # The gateway's own loopback address is the one address allowed.
    text = path.read_text(encoding="utf-8").replace("http://127.0.0.1", "").replace("127.0.0.1", "")
    assert not re.search(r"https?://|wss?://", text)
    assert not re.search(r"\+?\d[\d ()/-]{8,}\d", text)
    assert not re.search(r"\b(mzd_|sk-|xai-|API[A-Za-z0-9]{12})", text)
    assert not re.search(r"(KEY|SECRET|TOKEN)\s*=\s*[\"'][^\"']+", text)
