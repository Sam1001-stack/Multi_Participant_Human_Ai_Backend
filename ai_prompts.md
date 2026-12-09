# AI-Assisted Development Notes

This document records how AI assistance was used while building the Multi-Participant Human-AI Experiment Platform backend.

## Goal of AI use

Accelerate a time-boxed (~4 hour) FastAPI/PostgreSQL/WebSocket implementation while keeping the design interview-explainable: clear state machine, YAML-driven conditions, and a simple rule-based AI agent.

## Primary prompt themes

1. **Scope control** — Prefer a working, maintainable MVP over abstractions (no Alemmic, no external LLM, no multi-worker job queue).
2. **Anonymity constraint** — Never leak `participant_type` in schemas, REST responses, or WebSocket payloads; use Player A/B/C only.
3. **Backend authority** — Experiment timers and phase transitions must live on the server (`asyncio`), not the browser.
4. **Config-driven conditions** — Three experiment compositions must switch via `config.yml` only.
5. **Pragmatic structure** — Follow the recommended `backend/app/...` layout without empty boilerplate modules.

## What AI helped with

- Scaffolding FastAPI routers, Pydantic schemas, and SQLAlchemy models
- Drafting the WAITING → DISCUSSION → VOTING → RESULTS → COMPLETED engine
- WebSocket connection manager with reconnect + safe broadcast
- Rule-based AI message templates and deterministic vote selection
- Docker Compose with Postgres healthcheck
- Focused pytest coverage for allocation, votes, and tie-breaks
- README documentation of APIs, events, and policies

## What remained human-owned

- Final product requirements and anonymity policy
- Tie-breaking rule choice (alphabetical display name)
- Trade-offs (in-process timers, `create_all`, no LLM)
- Validation that public APIs omit participant types
- Running tests and fixing integration issues

## Suggested interview talking points

- How waiting-room human-slot counts differ by YAML condition while AI slots are pre-reserved
- Why votes are counted server-side and individual ballots stay hidden until results release
- How the AI agent stays indistinguishable in the public protocol
- Why a single-process asyncio timer is acceptable for this assessment scope
