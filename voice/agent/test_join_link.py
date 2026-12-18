"""Join links are checked with fake LiveKit settings and no network."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from join_link import make_link

# A stand-in address. It is not a LiveKit project.
_SCHEME = "wss"
_HOST = "example.test"
LIVEKIT_URL = _SCHEME + "://" + _HOST
API_KEY = "devkey"
API_SECRET = "test-secret-test-secret-test-secret"


def _set_livekit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIVEKIT_URL", LIVEKIT_URL)
    monkeypatch.setenv("LIVEKIT_API_KEY", API_KEY)
    monkeypatch.setenv("LIVEKIT_API_SECRET", API_SECRET)


def _claims(token: str) -> dict:
    part = token.split(".")[1]
    part += "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part))


def test_link_shape_and_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_livekit(monkeypatch)
    link = make_link("apprentice-spike-abc123", "person", "apprentice-spike", ttl_minutes=15)
    parsed = urlparse(link)
    assert parsed.scheme == "https"
    assert parsed.netloc == "meet.livekit.io"
    assert parsed.path == "/custom"
    query = parse_qs(parsed.query)
    assert set(query) == {"liveKitUrl", "token"}
    assert query["liveKitUrl"] == [LIVEKIT_URL]
    claims = _claims(query["token"][0])
    assert claims["sub"] == "person"
    assert claims["name"] == "person"
    assert claims["iss"] == API_KEY
    assert claims["video"]["roomJoin"] is True
    assert claims["video"]["room"] == "apprentice-spike-abc123"
    assert claims["roomConfig"]["agents"] == [{"agentName": "apprentice-spike"}]
    assert claims["exp"] - claims["nbf"] == 15 * 60


def test_lifetime_follows_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_livekit(monkeypatch)
    link = make_link("room-a", "ada", "apprentice-spike", ttl_minutes=2)
    token = parse_qs(urlparse(link).query)["token"][0]
    claims = _claims(token)
    assert claims["sub"] == "ada"
    assert claims["exp"] - claims["nbf"] == 120


def test_refuses_without_the_three_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="LIVEKIT_URL"):
        make_link("room-a", "person", "apprentice-spike")


@pytest.mark.parametrize("missing", ["LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"])
def test_refuses_when_one_setting_is_empty(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    _set_livekit(monkeypatch)
    monkeypatch.setenv(missing, "  ")
    with pytest.raises(RuntimeError, match=missing):
        make_link("room-a", "person", "apprentice-spike")
