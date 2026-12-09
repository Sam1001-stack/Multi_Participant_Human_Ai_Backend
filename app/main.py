"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import health, messages, results, sessions, voting
from app.config import get_config
from app.database import init_db
from app.services.experiment_engine import experiment_engine

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Validate config at startup — raises on invalid YAML.
    config = get_config()
    logger.info(
        "Loaded experiment config '%s' (humans=%s, ais=%s)",
        config.experiment.name,
        config.human_slot_count,
        config.ai_slot_count,
    )
    experiment_engine.refresh_config()
    init_db()
    yield
    # Cleanup any lingering timers on shutdown.
    # Sessions are ephemeral process-local tasks.


app = FastAPI(
    title="Multi-Participant Human-AI Experiment Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(sessions.router)
app.include_router(messages.router)
app.include_router(voting.router)
app.include_router(results.router)
