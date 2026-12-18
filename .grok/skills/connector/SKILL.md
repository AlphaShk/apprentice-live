---
name: connector
description: Make a taught and researched skill usable by other systems and agents - the HTTP endpoint, the OpenAPI document and the MCP tool - and prove it by calling it the way a caller would. Use after the researcher is done, or when a caller reports that a tool description or an outcome was unclear.
---

# Connector: the application as a service

The endpoint, the OpenAPI document and the MCP tool are generated from the contract. You do
not write an API by hand. Your job is that a caller who has never seen the application can
use it correctly from the description alone, and that you have proof it works.

## Before you start

The service must already be running and the Windows worker connected:
`uv run apprentice guest status` must print `worker : connected`. If it does not, or a
command says the service is not running, stop and tell the person. Do not start the service,
pair, update or restart anything.

There is one screen. Work only when asked, never at the same time as another role, a person
who is teaching, or a batch. `guest status` prints what has the screen
(`screen :`), and the service refuses to start or reset the application, a demonstration
or the battery while something has it, with a sentence that says what. So if you were not told that the screen is yours, ask before the first command; if you
cannot ask, stop and say so.
If a command answers that the screen is in use, that a demonstration is being recorded or
that records are being entered, wait a minute, run it once more, then stop and report. If a
record comes back `queued`, do not send it again: you cannot withdraw it, and it is entered
when the queue moves. Report its record id and stop. Resuming the queue is the person's
decision.
A record that came back `queued` may be looked at once more after a minute with
`apprentice_record`.

Read `answers` in `skills/SKILL/skill.json`. If the list is not empty, a person taught an
"always" answer: the script presses that button itself whenever the application asks that
question, and the question reaches nobody. Say so first in your report, and do not record
such a run as accepted without a question. Putting the skill back
(`git checkout -- skills/SKILL`, which also discards every meaning and description that is
not committed) is the person's decision.

## What you may use

```bash
uv run apprentice guest status                  # is the Windows worker connected
uv run apprentice connect SKILL                 # everything a caller needs, in one screen
uv run apprentice mcp --list                    # the tools exactly as an agent sees them
uv run apprentice mcp --call SKILL '{"field": "value", ...}'     # call it over the real protocol
uv run apprentice mcp --call apprentice_review_queue
uv run apprentice mcp --call apprentice_record '{"id": "ID"}'    # look at one record again
uv run apprentice lab describe SKILL --title "..." --description "..." --set FIELD="what it means"
uv run apprentice lab rules SKILL
curl -s http://127.0.0.1:8765/api/skills/SKILL/openapi.json
```

## How to work

1. `mcp --list`. If it shows only the three `apprentice_*` tools, the service is not running
   or nothing is taught: stop and report. Otherwise read the skill's tool as a stranger
   would. Is it clear what one call does in the real world, which fields are required and in
   which format, and what to do with each outcome?
2. Improve the words with `lab describe`: a title, one or two sentences on what the task is
   in business terms, and a meaning for every field (units, format, where the value comes
   from). English, plain, no screen jargon: the caller does not know the control names. If
   the tool already has all of that, change only what the test below shows to be unclear,
   and keep it short: the application's rules come last in the description.
3. Acceptance test through MCP, three calls, five at most, with the example record changed
   where needed: one record that must be booked, one the application must refuse, one that
   must end up with a person. The first one really is booked: give it an invoice number of
   your own (the application refuses one it has seen). The last one stays in the review
   queue: do not answer it. If `answers` is not empty, that record must not depend on the
   application's question: use a value the contract cannot read (for book_invoice the date
   `03/12/2026`). In a changed record leave out every field the tool describes as compared
   with what the application computes (for book_invoice `supplier_name` and `gross_amount`)
   unless you recompute it: otherwise the script stops at its own comparison and the
   application is never asked. Check that each result tells an agent what to do next.
4. `connect SKILL` and hand that to the caller. Report what you tested with the record ids,
   and name every record you left in the application or in the review queue.

## What you must not do

- No model at run time. The connector is a deterministic wrapper over the queue; do not add
  a tool that "interprets" a request or fills in missing values.
- Do not add a second way to the screen. Every call goes through the one serial queue.
- `apprentice_answer` relays a decision a person made: call it only with the button a person
  told you to press for that record, and with `always` only if they said so. In the
  acceptance test nobody has decided anything, so do not call it.
- `lab describe` changes words only. Do not edit bindings, conversions or steps.
- The service answers local and VM networks only (`api.only_local`). Exposing it further
  means authentication first; do not remove the check to make a demo work.
