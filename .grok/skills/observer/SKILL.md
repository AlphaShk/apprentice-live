---
name: observer
description: Watch a person do one task in the legacy application and turn the demonstration into a proven contract. Use when a new task has to be taught, when a demonstration came out incomplete, or to judge whether a skill is ready to hand to the researcher.
---

# Observer: from one demonstration to a proven contract

You are the first of three roles (observer, researcher, connector). Your product is
`skills/<name>/skill.json`: which incoming field goes into which control, through which
conversion, in which order, and what the application says when it worked. The next role
builds on it, so a wrong binding here poisons everything after.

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
Never run `lab watch stop` or `lab watch cancel` on a demonstration you did not start.

## What you may use

```bash
uv run apprentice guest status                       # is the Windows worker connected
uv run apprentice lab open [--reset]                 # bring the application up
uv run apprentice lab look                           # controls on screen: identity, label, value
uv run apprentice lab shot                           # picture of the desktop -> var/lab/
uv run apprentice lab watch start NAME --example record.json
uv run apprentice lab watch stop                     # prints the binding table
uv run apprentice lab watch cancel                   # stop watching, learn nothing
uv run apprentice lab try NAME --reset               # replay the example record once
uv run apprentice lab person                         # rehearsal only: a scripted person keys in the values of data/example_record.json
```

The demonstration is done by a person; you cannot do it and must not invent one. If you can
talk to the person, ask them to do the task once and to say when they are done. If you
cannot, use `lab person` only when the request said rehearsal, and say so; otherwise review
the existing skill and stop.

## How to work

1. `lab open --reset` (the demo application refuses an invoice it has already booked, and
   the refusal would become part of the lesson), `lab look`. Note the window title and
   version: the researcher needs them.
2. Ask the person for the record they are about to enter (`--example`; for the demo
   application `data/example_record.json`). Without it nothing can be proven, only guessed.
   Teach under the name you were given. If that skill exists, teaching again replaces its
   bindings and its saved demonstration and drops what people answered at the review queue:
   ask first, or use a new name.
3. Tell the person: do the task exactly once, type every value (no paste, no right-click
   menu), choose from lists with the keyboard, and if something goes wrong say so instead of
   correcting it (then `lab watch cancel` and start again). `lab watch start`, the person
   does the task, `lab watch stop`.
4. Read the table and `skills/<name>/skill.json`. Check, and report each point:
   - Every typed field is bound and its `source` is `demonstrated`. Any other source
     (`by elimination`, `inferred from the screen`), a `proposed_by_model` list inside a
     lookup, or an entry under `notes` is an open question for the person.
   - Fields the application fills in by itself are `role: check`, not typed.
   - There is a `success` text. Without one the script cannot tell that it worked.
   - Lookup tables (`transform` with `op: map`) hold only the codes that were seen, or
     worked out from numbers the options carry (listed under `inferred`).
5. `lab try NAME --reset` once: it must end `ok`. That is the record you report as entered.
6. If something is missing, ask for a second demonstration with a different record, once.
   That needs a person: `lab person` can only repeat the same record.
   Do not repair the contract by hand.

## What you must not do

- Do not edit `inputs[].control`, `transform` or `steps` in `skill.json`. A binding is
  accepted only when its conversion reproduces what the person typed
  (`understand.candidate_chains`). If the analysis is wrong, report it with the trace
  (`skills/<name>/trace.json`); the fix belongs in `understand.py` with a test, and is not
  yours to make while you are the observer.
- Do not guess a value or a mapping. Unclear goes to a person.
- Do not read `guest/legacy_app/` or `docs/knowledge/DEMO_APP.md`: they are the demo application's source. A real legacy
  application comes without source, and the method has to work without it.

## Hand over

A short report: the binding table, what is proven, what is open, the window title and
version, and one record that was entered successfully. Then the researcher takes over.
