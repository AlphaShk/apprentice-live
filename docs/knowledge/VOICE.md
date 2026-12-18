# Voice (owner E)

Area E is a voice agent on Mazed. The owner is tdmerci. The files are
`src/apprentice/voice/` (the gateway), `voice/agent/` (the Percept-1 agents and the join
page, a project of its own with its own dependencies), `voice/settings.json`,
`tests/test_voice_*` and this file. E touches no file of A to D. It uses only the
service's public HTTP API, as the connector does.

The case, the decision, the routes, the key and the service allow-list are the contract in
`docs/ARCHITECTURE.md`, section "Voice gateway". This file is how the area is built around
that contract.

## What the calls are for

Two uses, both for records that need a person:

- An **expert** (an accountant, an approver) is not called. They join a room when the join
  page asks them to, to clear up what the service could not decide.
- A **submitter** (whoever has the invoice) joins a room to supply a missing value, or one
  the application refused. They can also show a paper invoice to the camera (stretch, E7).

Calls are in English, and Percept-1 speaks English only. The application's own words stay
unchanged, and the English rendering is used only for speaking. A relayed decision always
names the application's original option or button. The person decides; the agent relays.
That is the same principle as `apprentice_answer`.

## The gateway

E is a separate small service, the voice gateway. It changes nothing in `service.py`,
`api.py` or `only_local`. Nothing in area E is reachable from the internet. The agent and
the person's phone both connect out to LiveKit; the agent's tools call the gateway on
127.0.0.1. The gateway listens at `VOICE_PORT` (default 8770) and talks to the main service
only at `127.0.0.1:APPRENTICE_PORT`.

Every gateway request needs the header `X-Voice-Key` equal to `APPRENTICE_VOICE_KEY`. The
gateway is not meant for every local process; loopback is not exempt. Without the variable
set, the gateway refuses to start.

Per-skill settings live in `voice/settings.json`, keyed by skill name, so `skill.json`
stays area B's format. With no entry for a skill, `app_language` is `"unknown"`, the
summary is the first three required inputs, and `never_always` is `*Freigabe*`,
`*approval*` and `*limit*`. The shape of a case and of a decision, the six kinds, and the
routes are in the architecture section. In short, the routes are `GET /voice/cases`,
`GET /voice/cases/{id}`, `POST /voice/cases/{id}/decide`, `GET /voice/records/{id}`,
`GET /voice/skills/{name}/schema`, `POST /voice/skills/{name}/check`,
`POST /voice/skills/{name}/run`, `POST /voice/calls` and `GET /voice/health`. Every answer
carries `ok` and `say`, one plain-English sentence the agent can read aloud, and every
answer comes within 40 seconds. `GET /voice/records/{id}` is how the agent follows a record
that was still being entered.

## Rooms and the join page

Issue #26. The join page lives in `voice/agent/`, on 127.0.0.1. It reads open cases from
the gateway every 3 seconds. A batch is complete when no new case has come for 10 seconds.
It shows "3 invoices need you" per route, with a QR code and a link, and plays a ring
sound when new cases arrive. The link opens a LiveKit room whose token dispatches the
agent `apprentice-expert` or `apprentice-submitter`. The room's metadata carries the case
ids. Links live 15 minutes and are never logged or written to a file. A case is not
offered again within 10 minutes. If nobody joins, the case stays on the review page,
logged, with no retry loop. One room at a time; it is closed when its cases are done.
Built in `voice/agent/rooms.py` (the logic, no network) and `voice/agent/join_page.py`
(the page at `http://127.0.0.1:8771`, `JOIN_PORT`); how to run it is in
`voice/agent/README.md`. Decided while building it: a room takes at most 12 cases, so the
QR code stays scannable; it closes 10 seconds after its last case is done or when the
person has left; a link nobody used is logged to the call log as an `end` with reason
`nobody joined`, and its cases are not offered again while they stay open. The agent finds
the case ids in its job metadata, `{"route": ..., "cases": [...]}`, the same as the room's.
Learned on 18 December: with the computer's clock an hour behind, LiveKit refused every
join link as an invalid token, the room stayed empty and no agent came; the server API still
worked, its tokens live 6 hours. The page now warns at start when its clock is more than a
minute off LiveKit's. Sync the VM laptop's clock before the demo.
Secrets are only in the root `.env`: `MAZED_API_KEY`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`,
`LIVEKIT_API_SECRET` and `APPRENTICE_VOICE_KEY`.

## Call log

E keeps its own database, `var/voice.sqlite`. Calls store the room session id, route, case
ids, started, ended and close reason. The agent reports the start and the end with
`POST /voice/calls`. Decisions store the case, the call, the option or value, always,
heard, and the outcome after the retry. The review page is not changed by E.

## How the agent speaks

Issue #27. The agents are `voice/agent/expert.py` and `voice/agent/submitter.py`, with the
instructions in files beside them. Their tools call the gateway with the key.

- Short sentences, and no control names.
- Use `text_en` and say it is a translation. If `text_en` is null, render it yourself and
  say so.
- Offer only the case's options. Read the choice back and wait for a yes.
- Ask about "always" only when `may_always` is true.
- Read an IBAN back in groups of four, and an invoice number letter by letter.
- Call `check` before relaying a value.
- Fill the silence while the record is typed.
- Follow a record that is still running with `GET /voice/records/{id}`, and close the room
  when its cases are done.
- If the answer fits no option, say it stays in the review queue.

## Reading a paper invoice

Issue #29, a stretch. The person holds the invoice to the camera. The agent reads the
fields one by one, speaks each value back and waits for a yes. IBAN and amounts are
confirmed group by group. Then `check`, then `run`. Nothing the camera read is sent
without that yes.

## Demo

On a freshly reset application, with `data/demo_short.csv`:

- One row is booked. E012 and E013 are refused in the application's words. The ambiguous
  date, NET14 and W101 need a person.
- The join page rings, the expert scans the QR code, and one conversation clears NET14,
  taught as "14 Tage netto", and W101. "Always" is not offered for W101: it is an approval.
- The submitter clears the date, and the E012 IBAN as `refused_fixable`.
- A second NET14 invoice then books with no call.
- Last, if E7 is done: a paper invoice is shown to the camera, read, confirmed and booked.

## Fallbacks and cut order

If there is no Percept-1, the review page does everything as before.

Cut first the paper invoice, then the batching, then the submitter. One expert conversation
about one case is the minimum.

## Issues of area E

In order, as on the board:

1. E0 (#19, done) writes the area down: ownership, this file, and the Voice gateway section.
2. E0b (#23, done) brings those docs in line with Percept-1.
3. E1 (#18) is the spike. Its sections in this file are "Mazed facts" and "Spike".
4. E2 (#24) is the case logic, `src/apprentice/voice/cases.py`, with no dependencies.
5. E3 (#25) is the gateway, `gateway.py` and `backend.py`, tested against a fake service.
6. E4 (#26) is rooms and the join page, gated on #18.
7. E5 (#27) is the two agents, `voice/agent/expert.py` and `voice/agent/submitter.py`.
8. E6 (#28) is the end to end run on the VM laptop (needs-vm).
9. E7 (#29) is the stretch: a paper invoice read from the camera.

Live parts (E4 on) start after cut line 1. E2 and E3 can start now.

## Mazed facts

From the Percept-1 page (percept.mazed.ai, one page):

- Percept-1 is a full-duplex speech-to-speech model that also sees the person's camera or
  screen share. It runs only inside a LiveKit room, through the Python plugin
  `livekit-plugins-mazed` 0.1.0 (a wheel from that page; Python 3.10 or later,
  `livekit-agents` 1.8 or later). The spike installed `livekit-agents` 1.9.5.
- The model is `mazed.realtime.RealtimeModel(voice=...)` in an `AgentSession`. Tools are
  `@function_tool` functions in our own process: a tool has 55 seconds, and a result is cut
  at about 14 KB. There is no MCP.
- Requests carry `Authorization: Bearer <MAZED_API_KEY>`. `GET /v1/health` answers
  `{"ok": true, "model": "percept-1"}`; it refuses Python's default user agent, so the spike
  sends its own.
- English only. It cannot dial out (inbound phone calls through LiveKit SIP are a beta). It
  sends no images or video back. There are no webhooks. Sessions at once are limited per
  key. The team key has 50 dollars of credit.

Tried on 18 December with `voice/agent/spike.py` and a phone:

- **a. Joining.** The link from `join_link.py` opens LiveKit's hosted Meet page
  (`meet.livekit.io/custom`) with a room token. The token names the agent in its room
  configuration, so LiveKit sends `apprentice-spike` into the room by itself; no dispatch
  call is needed. The worker registers with LiveKit Cloud in a few seconds. From opening the
  link to the greeting took 5 to 15 seconds.
- **b. Waiting.** `wait_and_answer` for 10, 30 and 50 seconds each came back and the agent
  said the result. So a gateway answer within 40 seconds is safe inside the 55-second limit.
- **c. The application's words.** Given the German W101 message, the agent's English was
  faithful (amount and limit kept), it said that it was a translation, and it named the two
  options. Rendering in the call works; the gateway's `text_en` is still worth having for
  the read-back.
- **d. A paper invoice.** Not tried: no invoice was at hand. E7 (#29) has to try reading
  from the camera first, before anything is built on it.
- **e. A shared screen.** Not tried.
- **f. Questions for Mazed** (credit per minute, sessions at once, SIP callers, video to the
  person): not asked yet. Until they are answered, keep one room at a time and keep calls
  short.

The QR code of a join link is large: the token makes the link several hundred characters
long, and its code is about 87 columns by 44 lines in a terminal even with the lowest error
correction. The join page (#26) shows the code as an image instead.

## Spike

`voice/agent/` is its own uv project (`package = false`); its `.venv` is git-ignored. The
scripts read the root `.env`: `MAZED_API_KEY`, `MAZED_API_URL`, `LIVEKIT_URL`,
`LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET`. No value is printed or stored.

```bash
uv sync --project voice/agent
uv run --project voice/agent python voice/agent/spike.py check   # Mazed health, LiveKit settings present
uv run --project voice/agent python voice/agent/spike.py dev     # wait for "registered worker"
uv run --project voice/agent python voice/agent/join_link.py     # second terminal: a link and its QR code
uv run --project voice/agent pytest voice/agent                  # the link tests, no network
```

Each `join_link.py` run makes a fresh room `apprentice-spike-<6 hex>` and a token valid for
15 minutes. Run only one `spike.py dev` at a time: workers with the same agent name share
the rooms. The agent offers three tests: waiting (`wait_and_answer`), the W101 message
(`application_message`) and reading an invoice (`record_reading`, one call per field). Every
tool call and every speech and transcription event is printed in the `dev` terminal. Stop
the agent with Ctrl+C; a room left open uses credit. `dev` prints that it is deprecated in
favour of `lk agent dev`; it still works.
