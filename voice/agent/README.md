# Voice agent

The expert and submitter agents (`agents.py`, issue #27), the join page (`join_page.py`,
issue #26) and the spike: a throwaway Percept-1 agent that joins one LiveKit room, so we can
see how tools, English, the camera and screen share behave. This folder is its own project.
It does not change the service.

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

## Join page

```bash
uv run --project voice/agent python voice/agent/join_page.py
```

It opens `http://127.0.0.1:8771` (`JOIN_PORT`) and needs the voice gateway running
(`uv run apprentice-voice`, `VOICE_PORT`, default 8770) and `APPRENTICE_VOICE_KEY` plus the
three LiveKit settings in the root `.env`. Every 3 seconds it reads the open cases of both
routes from the gateway. A route's batch is complete when no new case came for 10 seconds;
then the page shows "N invoices need you", a QR code and a link, and rings (click "Turn on
the ring" once, browsers keep sound off until then). The link opens a LiveKit room whose
token dispatches `apprentice-expert` or `apprentice-submitter`; the room's metadata and the
agent's job metadata are `{"route": ..., "cases": [...]}`. At most 12 cases go in one room.

- One room at a time. It is closed 10 seconds after its last case is done, or when the
  person has left; stopping the page with Ctrl+C closes it too.
- A link lives 15 minutes. A case is not offered again within 10 minutes of its offer.
- Nobody joined: the cases stay on the review page, the call log gets an `end` with reason
  `nobody joined`, and they are not offered again while they stay open. A restart of the
  page forgets this.
- Links and tokens are never logged or written to a file: the access log is off, the page
  is not cached, and log lines name rooms and cases only. The page answers only to the host
  names `127.0.0.1` and `localhost`.
- At start the page compares this computer's clock with LiveKit's server. A clock more than
  a minute off makes LiveKit refuse every join link as an invalid token (a link lives 15
  minutes from this computer's time); the page then says so in its log and at its top.

## The agents

```bash
uv run --project voice/agent python voice/agent/agents.py dev --route expert
uv run --project voice/agent python voice/agent/agents.py dev --route submitter
```

One process per route: LiveKit's agent server serves one agent name. Each waits until
`registered worker`; then the join page's rooms bring them in by themselves. They need the
voice gateway running and `APPRENTICE_VOICE_KEY` in the root `.env`, besides the Mazed and
LiveKit settings. The expert speaks with the voice "sophie", the submitter with "derek".

- On start the agent reads the case ids from its job's metadata, loads each case from the
  gateway (dropping those no longer open) and posts the start to `/voice/calls`.
- Its tools (`tools.py`) are `next_case`, `decide`, `record_status`, `end_call`, and for the
  submitter `check_value`. They call the gateway only, and refuse what would decide for the
  person: no default option, no "always" unless allowed, nothing without the person's
  words, no value that `check_value` did not see fit.
- What they say is in `instructions/expert.md` and `instructions/submitter.md`.
- The call ends when the cases are handled, the person leaves, or after 10 minutes; the
  end is logged and the room closed. The terminal shows what each side said and every tool
  call; it never shows a link or a key.

To try the join page with the spike agent instead, run `spike.py dev` and

```bash
uv run --project voice/agent python voice/agent/join_page.py --agent apprentice-spike
```

Tests (no network): `uv run --project voice/agent pytest voice/agent`.
