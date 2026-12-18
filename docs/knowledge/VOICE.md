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
2. E0b (#23, this) brings those docs in line with Percept-1.
3. E1 (#18) is the spike. Its sections in this file are "Mazed facts" and "Spike".
4. E2 (#24) is the case logic, `src/apprentice/voice/cases.py`, with no dependencies.
5. E3 (#25) is the gateway, `gateway.py` and `backend.py`, tested against a fake service.
6. E4 (#26) is rooms and the join page, gated on #18.
7. E5 (#27) is the two agents, `voice/agent/expert.py` and `voice/agent/submitter.py`.
8. E6 (#28) is the end to end run on the VM laptop (needs-vm).
9. E7 (#29) is the stretch: a paper invoice read from the camera.

Live parts (E4 on) start after cut line 1. E2 and E3 can start now.

## Mazed facts

Filled in by issue #18.

## Spike

Filled in by issue #18.
