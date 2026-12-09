# AI-Assisted Development Log (Backend)

Assessment encourages AI tooling. This log records models, tools, and the prompts/themes used to build the FastAPI backend.

## Tools & models

| Tool | Model / mode | Used for |
| --- | --- | --- |
| Cursor Agent | Composer / Auto (Grok Build) | Scaffolding, engine, WS, Docker, tests, docs, live QA |
| Cursor IDE | Inline edits | Small fixes while reviewing diffs |

Exact chat transcripts live in the Cursor session history for this workspace; this file is the submission-facing summary of prompts and outcomes.

## Goal of AI use

Accelerate a time-boxed (~4 hour) FastAPI / PostgreSQL / WebSocket MVP while keeping interview-explainable design: YAML conditions, server-owned timers, blind anonymity, rule-based AI (no external LLM).

## Prompt log (chronological themes)

### 1. Scope & stack
**Prompt intent:** Build a FastAPI + Postgres backend for a 3-player decision experiment with Docker Compose, YAML config for 3H / 2H+1AI / 1H+2AI, and no over-engineering within 4 hours.

**Outcome:** App layout under `app/`, `config.yml` + `configs/*.yml`, Docker Compose with Postgres healthcheck.

### 2. Anonymity / blind condition
**Prompt intent:** Participants must never learn who is human vs AI. Never expose `participant_type` on REST or WebSocket. Use Player A/B/C only.

**Outcome:** Public schemas omit types; waiting room hides AI seats until start; human-slot counters for waiting progress.

### 3. State machine & timers
**Prompt intent:** Backend must own WAITING → DISCUSSION → VOTING → RESULTS → COMPLETED. Discussion ~1 minute per round. Frontend countdown is display-only.

**Outcome:** `ExperimentEngine` with asyncio timers; `round_duration_seconds: 60`; `results_transition_seconds: 5`; WS events for phase changes.

### 4. Join / waiting room
**Prompt intent:** Humans wait until required human slots are filled, then auto-start. Support joining with or without session id.

**Outcome:** `POST /api/sessions/join`, `FOR UPDATE` seat claim, `maybe_start_experiment`.

### 5. Chat, votes, results
**Prompt intent:** Real-time discussion messages; private votes; show tallies and Decision Maker; document tie-breaks and AI behavior.

**Outcome:** REST message write + WS fan-out; vote uniqueness; alphabetical tie-break; final DM from combined rounds.

### 6. Rule-based AI agent
**Prompt intent:** No paid LLM API. AI should chat and vote indistinguishably in the public protocol.

**Outcome:** Template messages + delayed posting; deterministic vote preference among eligible candidates.

### 7. WebSocket reconnect
**Prompt intent:** Reconnect must not wipe the new connection when an old socket closes.

**Outcome:** Last-socket-wins manager; disconnect only if the closing socket is still active.

### 8. Tests, scenarios, health UI
**Prompt intent:** Validate A/B/C; assert no type leakage; add a readable status page.

**Outcome:** pytest suite, `scripts/run_scenarios.py`, `/health` + `/status`.

### 9. Assessment alignment fixes
**Prompt intent:** Resolve partial requirements — ~60s rounds and a clearer AI usage log for submission.

**Outcome:** All YAML profiles set to 60s discussion / 5s results pause; this log expanded.

## What remained human-owned

- Final product requirements and anonymity policy
- Tie-break rule (alphabetical display name)
- Trade-offs: in-process timers, `create_all` (no Alembic), no LLM
- Manual validation that public APIs omit participant types
- Running tests and deciding what to defer under the 4-hour limit

## Interview talking points

- Waiting-room human-slot counts vs pre-reserved AI seats
- Why ballots stay private until `results_released`
- Why rule-based AI is enough for this assessment
- Why a single-process asyncio timer is acceptable for the demo scope
