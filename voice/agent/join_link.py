"""Mint a one-room join link for the spike agent.

The link is printed in the terminal that runs this file. It is never written
to disk. The LiveKit settings are read from the environment, which the script
loads from the repository root `.env`.
"""

from __future__ import annotations

import os
import secrets
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode

import qrcode
from dotenv import load_dotenv
from livekit.api import AccessToken, RoomAgentDispatch, RoomConfiguration, VideoGrants

LIVEKIT_SETTINGS = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
AGENT_NAME = "apprentice-spike"


def load_env() -> None:
    """Load the repository root `.env`, two folders above this file."""
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def make_link(
    room: str,
    identity: str,
    agent_name: str,
    ttl_minutes: int = 15,
    *,
    metadata: str = "",
    departure_timeout: int = 0,
) -> str:
    """Return a LiveKit Meet URL that joins `room` and dispatches `agent_name`.

    `metadata` becomes the room's metadata and the agent's job metadata, so the agent knows
    what the room is for. `departure_timeout` closes the room that many seconds after the
    last person left; 0 keeps LiveKit's default.
    """
    url, api_key, api_secret = _livekit_settings()
    if ttl_minutes <= 0:
        raise RuntimeError("A join link needs a positive lifetime in minutes.")
    token = (
        AccessToken(api_key, api_secret)
        .with_identity(identity)
        .with_name(identity)
        .with_grants(VideoGrants(room_join=True, room=room))
        .with_room_config(
            RoomConfiguration(
                metadata=metadata,
                departure_timeout=departure_timeout,
                agents=[RoomAgentDispatch(agent_name=agent_name, metadata=metadata)],
            )
        )
        .with_ttl(timedelta(minutes=ttl_minutes))
        .to_jwt()
    )
    # liveKitUrl is the room's own address; token is the room-scoped join token.
    query = urlencode({"liveKitUrl": url, "token": token})
    return "https://meet.livekit.io/custom?" + query


def _livekit_settings() -> tuple[str, str, str]:
    values = [os.environ.get(name, "").strip() for name in LIVEKIT_SETTINGS]
    missing = [name for name, value in zip(LIVEKIT_SETTINGS, values) if not value]
    if missing:
        raise RuntimeError(
            "Set " + ", ".join(missing) + " in the root .env before making a join link."
        )
    return values[0], values[1], values[2]


def main() -> None:
    load_env()
    room = AGENT_NAME + "-" + secrets.token_hex(3)
    link = make_link(room, "person", AGENT_NAME)
    print(link)
    # The token makes the link long; the lowest error correction keeps the code small enough
    # for one terminal screen, and a screen shows it without damage.
    code = qrcode.QRCode(border=1, error_correction=qrcode.constants.ERROR_CORRECT_L)
    code.add_data(link)
    code.make(fit=True)
    code.print_ascii(invert=True)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
