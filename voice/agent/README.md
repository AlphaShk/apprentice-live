# Voice spike

A throwaway Percept-1 agent that joins one LiveKit room, so we can see how
tools, English, the camera and screen share behave. This folder is its own
project. It does not change the service.

## Setup

From the repository root:

```bash
uv sync --project voice/agent
```

The scripts read the root `.env`, the directory that contains `voice/`. They
need `MAZED_API_KEY`, `MAZED_API_URL`, `LIVEKIT_URL`, `LIVEKIT_API_KEY` and
`LIVEKIT_API_SECRET`. This folder does not store those values.

## Check

```bash
uv run --project voice/agent python voice/agent/spike.py check
```

This asks Percept whether it is up, and checks that the three LiveKit settings
are present. It prints no values.

## Room

```bash
uv run --project voice/agent python voice/agent/spike.py dev
```

Wait until the worker is registered. In a second terminal:

```bash
uv run --project voice/agent python voice/agent/join_link.py
```

Each run uses a fresh room. The terminal shows a link and a QR code of that
link. Scan the QR code with a phone and allow the microphone and the camera.
Stop the agent with Ctrl+C. A room left open uses credit.

The agent speaks English. It can wait, read one German application message,
and note fields it sees on a paper invoice.
