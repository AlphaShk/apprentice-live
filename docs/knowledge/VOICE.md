# Voice (owner E)

Area E is a voice agent on Mazed. The owner is tdmerci. The files are
`src/apprentice/voice/`, `voice/`, `scripts/voice_probe.py`, `tests/test_voice_*` and this
file. E touches no file of A to D. It uses only the service's public HTTP API, as the
connector does.

The case, the decision, the routes, the key and the service allow-list are the contract in
`docs/ARCHITECTURE.md`, section "Voice gateway". This file is how the area is built around
that contract.

## What the calls are for

Two uses, both for records that need a person:

- An **expert** (an accountant, an approver) is called to clear up what the service could
  not decide.
- A **submitter** (whoever has the invoice) is called to supply a missing value, or one the
  application refused.

Calls are in English. The application may be English or German (the demo applications of
#17 include English ones; FIBU-EINGANG is German). The application's own words are quoted
unchanged, and translated aloud only when the application's language differs from the
call's. A relayed decision always names the application's original option or button. The
person decides; the agent relays. That is the same principle as `apprentice_answer`.

## The gateway

E is a separate small service, the voice gateway. It changes nothing in `service.py`,
`api.py` or `only_local`. It listens on `127.0.0.1` at `VOICE_PORT` (default 8770) and
talks to the main service only at `127.0.0.1:APPRENTICE_PORT`. A tunnel, if any, points at
the gateway only, never at the service.

Every gateway request needs the header `X-Voice-Key` equal to `APPRENTICE_VOICE_KEY`.
Loopback is not exempt, because through a tunnel every caller looks local. Without the
variable set, the gateway refuses to start. The key comes first, the tunnel after.

Per-skill settings live in `voice/settings.json`, keyed by skill name, so `skill.json`
stays area B's format. With no entry for a skill, `app_language` is `"unknown"`, the
summary is the first three required inputs, and `never_always` is `*Freigabe*`,
`*approval*` and `*limit*`. The shape of a case and of a decision, the six kinds, and the
routes are in the architecture section. In short, the routes are `GET /voice/cases`,
`GET /voice/cases/{id}`, `POST /voice/cases/{id}/decide`, `GET /voice/skills/{name}/schema`,
`POST /voice/skills/{name}/check`, `POST /voice/skills/{name}/run` and `GET /voice/health`.
Every answer carries `ok` and `say`, one plain-English sentence the agent can read aloud.

## Calling

Issue E4. The gateway checks for open cases every 3 seconds. It waits until no new case has
come for 10 seconds, so a CSV batch ends up in one call, then places one call per contact
with the case ids in the call's brief. A case is not called about again within 10 minutes.
No answer, or a failed call: the case stays on the review page, logged, with no retry loop.
`VOICE_DRY_RUN=1` prints the call instead of placing it. Contacts are in `.env` only
(`VOICE_EXPERT_CONTACT`, `VOICE_SUBMITTER_CONTACT`), never in a committed file.

## Call log

E keeps its own database, `var/voice.sqlite`. Calls store id, route, case ids, started,
ended and outcome. Decisions store the case, the call, the option or value, always, heard,
and the outcome after the retry. The review page is not changed by E.

## How the agent speaks

Issue E5. The scripts live in `voice/agents/*.md`, with `tools.json`.

- Short sentences, and no control names.
- Quote `text` directly when `app_language` is English. Otherwise say "the application
  says, translated:".
- Offer only the case's options. Read the choice back and wait for a yes.
- Ask about "always" only when `may_always` is true.
- Read an IBAN back in groups of four, and an invoice number letter by letter.
- Call `check` before relaying a value.
- Fill the silence while the record is typed.
- If the answer fits no option, say it stays in the review queue.

## Demo

On a freshly reset application, with `data/demo_short.csv`:

- One row is booked. E012 and E013 are refused in the application's words. The ambiguous
  date, NET14 and W101 need a person.
- One expert call clears NET14, taught as "14 Tage netto", and W101. "Always" is not
  offered for W101: it is an approval.
- The submitter call clears the date, and the E012 IBAN as `refused_fixable`.
- A second NET14 invoice then books with no call.

## Fallbacks and cut order

If no outgoing call can be placed, the person joins the call from a link, or calls in. If
there is no Mazed at all, the review page does everything as before.

Cut first full intake by voice, then the batching, then the submitter calls. One expert
call about one case is the minimum.

## Issues of area E

In order:

1. E0 (#19) writes the area down: ownership, this file, and the Voice gateway section.
2. E1 (#18) is the Mazed spike. Its sections in this file are "Mazed facts" and "Probe".
3. E2 is the case logic, `src/apprentice/voice/cases.py`, with no dependencies.
4. E3 is the gateway, `gateway.py` and `backend.py`, tested against a fake service.
5. E4 is calling, `caller.py` and `mazed.py`, gated on E1.
6. E5 is the agent scripts, `voice/agents/*.md` and `tools.json`.
7. E6 is the end to end run on the VM laptop (needs-vm).
8. E7 is the stretch: full intake by voice.

Live parts (E4 on) start after cut line 1. E2 and E3 can start now.

## Mazed facts

Filled in by issue #18.
