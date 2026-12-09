# Multi-Participant Human-AI Experiment Platform — Backend

Backend for a 3-participant group decision-making experiment (Center for Humans and Machines / MPIB technical assessment).

Supports three YAML-configurable conditions without code changes:

1. Three Humans
2. Two Humans + One AI Agent
3. One Human + Two AI Agents

Human participants always see neutral identities (**Player A / B / C**). Participant types are never exposed on REST or WebSocket APIs.

## Live demo

| Service | URL |
| --- | --- |
| Frontend | https://multi-participant-human-ai-frontend.vercel.app |
| Backend API | https://multi-participant-human-ai-backend.vercel.app |
| API docs | https://multi-participant-human-ai-backend.vercel.app/docs |
| Health | https://multi-participant-human-ai-backend.vercel.app/health |
| Status UI | https://multi-participant-human-ai-backend.vercel.app/status |

> Note: Vercel serverless is fine for REST demos; for reliable WebSocket timers in multi-participant runs, prefer local Docker / an always-on host.

## Architecture

- **FastAPI** REST + WebSocket API
- **PostgreSQL** persistence (sessions, participants, messages, votes, results)
- **SQLAlchemy** ORM
- **Backend-owned state machine** with `asyncio` timers (frontend timers are not trusted)
- **Rule-based AI agent** (no external LLM)
- **Docker Compose** for local run

```
backend/
  app/
    main.py
    config.py
    database.py
    models.py
    schemas.py
    api/          # REST + WS routes
    services/     # session, engine, voting, AI, websockets
    core/         # status enums
  config.yml
  Dockerfile
  docker-compose.yml
  tests/
```

## Technology stack

Python 3.11+, FastAPI, Uvicorn, PostgreSQL, SQLAlchemy, Pydantic, PyYAML, WebSockets, Docker, python-dotenv.

## Prerequisites

- Docker + Docker Compose
- (Optional for local tests) Python 3.11+

## Quick start (Docker)

```bash
cd backend
cp .env.example .env
docker compose up --build
```

API: `http://localhost:8000`  
Docs: `http://localhost:8000/docs`  
Health JSON: `GET /health`  
Status UI: `GET /status` (also `/health/ui`)

Compose starts PostgreSQL (with healthcheck + volume) and the FastAPI app after the DB is ready.

## Configuration switching

Edit `config.yml`, then restart:

```bash
docker compose restart backend
```

### Example: Three Humans

```yaml
participants:
  - id: "A"
    type: "human"
  - id: "B"
    type: "human"
  - id: "C"
    type: "human"

ai_agent:
  enabled: false
```

### Example: Two Humans + One AI

```yaml
participants:
  - id: "A"
    type: "human"
  - id: "B"
    type: "human"
  - id: "C"
    type: "ai"

ai_agent:
  enabled: true
  response_delay_seconds: 3
  message_strategy: "rule_based"
```

### Example: One Human + Two AIs

```yaml
participants:
  - id: "A"
    type: "human"
  - id: "B"
    type: "ai"
  - id: "C"
    type: "ai"

ai_agent:
  enabled: true
```

Invalid configs (wrong slot count, AI slots with agent disabled, unsupported types) fail at startup.

Waiting-room behavior:

| Config | Human slots shown | Auto-start when |
|--------|-------------------|-----------------|
| 3 humans | 0/3 | 3 humans joined |
| 2H + 1AI | 0/2 | 2 humans joined (AI pre-reserved) |
| 1H + 2AI | 0/1 | 1 human joined |

## Experiment state machine

```
WAITING
  → DISCUSSION (round 1) → VOTING → RESULTS
  → DISCUSSION (round 2) → VOTING → RESULTS
  → COMPLETED
```

Backend timers control discussion length (`round_duration_seconds`) and post-results transition (`results_transition_seconds`). Messages are rejected outside `DISCUSSION`; votes are rejected outside `VOTING`.

## REST API

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Health check |
| GET | `/api/config` | Public experiment params (no types) |
| POST | `/api/sessions` | Create session |
| POST | `/api/sessions/join` | Join (`session_id` optional) |
| GET | `/api/sessions/{id}` | Public session state |
| GET | `/api/sessions/{id}/participants` | Anonymous participants |
| POST | `/api/sessions/{id}/messages` | Discussion message |
| POST | `/api/sessions/{id}/vote` | Cast vote |
| GET | `/api/sessions/{id}/results` | Released results |

Join response returns `participant_id` and `display_name` only (never `participant_type`).

### Vote body

```json
{
  "participant_id": "<uuid>",
  "round_number": 1,
  "candidate_id": "<uuid>"
}
```

## WebSocket

`WS /ws/{session_id}/{participant_id}`

Event envelope:

```json
{ "type": "event_name", "payload": {} }
```

Events: `participant_joined`, `waiting_room_update`, `experiment_started`, `round_started`, `new_message`, `round_ended`, `voting_started`, `vote_submitted`, `results_released`, `experiment_completed`, `error`.

Reconnects replace the previous connection for the same participant. Broadcast failures on one client do not stop delivery to others.

## AI agent

Rule-based participant (`message_strategy: rule_based`):

- Posts short discussion messages with configurable delay
- Votes using a simple deterministic preference among eligible candidates
- Uses the same neutral display names
- Never discloses that it is an AI
- No external LLM API

## Voting and tie-breaking

- One vote per participant per round (DB unique constraint + app check)
- Self-voting disabled when `prevent_self_voting: true`
- Individual choices are not broadcast; only submission counts are
- After all votes: tallies are stored and released
- **Tie-break:** among tied candidates, choose the earliest alphabetical `display_name` (`Player A` < `Player B` < `Player C`)
- Final **Decision Maker** = highest combined vote total across both rounds, same tie-break

## Tests

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -q
```

Coverage focuses on config validation, allocation, waiting room, messages, duplicate votes, tallies, ties, and final Decision Maker.

## Assessment defaults (config.yml)

| Knob | Value | Why |
| --- | --- | --- |
| `discussion_rounds` | `2` | Required by the brief |
| `round_duration_seconds` | `60` | “Around 1 minute per round” |
| `results_transition_seconds` | `5` | Short pause so intermediate results are readable |
| `prevent_self_voting` | `true` | Common-sense voting rule |
| AI strategy | `rule_based` | No external LLM; interview-explainable |

Profiles under `configs/` mirror these defaults for Scenarios A/B/C.

## Implementation trade-offs

- Timers and AI tasks live in-process (`asyncio`). Fine for a single-node assessment demo; a multi-worker / serverless deploy would need a shared scheduler (or an always-on host).
- AI is intentionally rule-based for explainability in interviews.
- Schema creation uses `create_all` at startup (no Alembic) to keep the 4-hour scope small.
- `GET /api/config` exposes human slot counts for waiting-room UX but never participant type maps.
- Tie-break and final Decision Maker use alphabetical `display_name` (`Player A` < `B` < `C`).

## Related docs

- `ai_prompts.md` — AI usage log (models/tools + prompt themes) required by the assessment
