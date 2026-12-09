"""Shared pytest fixtures using an in-memory SQLite database."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure app imports use a local SQLite URL before engine creation in modules under test.
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"

from app.config import AppConfig, load_config  # noqa: E402
from app.database import Base  # noqa: E402
from app import models  # noqa: F401, E402
from app.services.experiment_engine import ExperimentEngine  # noqa: E402


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    return tmp_path


def write_config(path: Path, data: dict) -> Path:
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


@pytest.fixture
def three_humans_config(tmp_path: Path) -> AppConfig:
    path = write_config(
        tmp_path / "config.yml",
        {
            "experiment": {
                "name": "Test",
                "participants_per_session": 3,
                "discussion_rounds": 2,
                "round_duration_seconds": 60,
                "voting_enabled": True,
                "reveal_results_after_each_round": True,
                "results_transition_seconds": 1,
                "prevent_self_voting": True,
            },
            "participants": [
                {"id": "A", "type": "human"},
                {"id": "B", "type": "human"},
                {"id": "C", "type": "human"},
            ],
            "ai_agent": {
                "enabled": False,
                "response_delay_seconds": 0,
                "message_strategy": "rule_based",
            },
        },
    )
    return load_config(path)


@pytest.fixture
def two_humans_one_ai_config(tmp_path: Path) -> AppConfig:
    path = write_config(
        tmp_path / "config.yml",
        {
            "experiment": {
                "name": "Test",
                "participants_per_session": 3,
                "discussion_rounds": 2,
                "round_duration_seconds": 60,
                "voting_enabled": True,
                "reveal_results_after_each_round": True,
                "results_transition_seconds": 1,
                "prevent_self_voting": True,
            },
            "participants": [
                {"id": "A", "type": "human"},
                {"id": "B", "type": "human"},
                {"id": "C", "type": "ai"},
            ],
            "ai_agent": {
                "enabled": True,
                "response_delay_seconds": 0,
                "message_strategy": "rule_based",
            },
        },
    )
    return load_config(path)


@pytest.fixture
def one_human_two_ai_config(tmp_path: Path) -> AppConfig:
    path = write_config(
        tmp_path / "config.yml",
        {
            "experiment": {
                "name": "Test",
                "participants_per_session": 3,
                "discussion_rounds": 2,
                "round_duration_seconds": 60,
                "voting_enabled": True,
                "reveal_results_after_each_round": True,
                "results_transition_seconds": 1,
                "prevent_self_voting": True,
            },
            "participants": [
                {"id": "A", "type": "human"},
                {"id": "B", "type": "ai"},
                {"id": "C", "type": "ai"},
            ],
            "ai_agent": {
                "enabled": True,
                "response_delay_seconds": 0,
                "message_strategy": "rule_based",
            },
        },
    )
    return load_config(path)


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def engine_for_config(two_humans_one_ai_config: AppConfig) -> ExperimentEngine:
    eng = ExperimentEngine()
    eng.config = two_humans_one_ai_config
    eng.ai_agent = __import__("app.services.ai_agent", fromlist=["build_ai_agent"]).build_ai_agent(
        two_humans_one_ai_config
    )
    return eng
