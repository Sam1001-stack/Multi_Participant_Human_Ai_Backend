"""Configuration validation tests."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.config import load_config


def _write(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "config.yml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


BASE = {
    "experiment": {
        "name": "Test",
        "participants_per_session": 3,
        "discussion_rounds": 2,
        "round_duration_seconds": 60,
        "voting_enabled": True,
        "reveal_results_after_each_round": True,
    },
    "participants": [
        {"id": "A", "type": "human"},
        {"id": "B", "type": "human"},
        {"id": "C", "type": "ai"},
    ],
    "ai_agent": {
        "enabled": True,
        "response_delay_seconds": 3,
        "message_strategy": "rule_based",
    },
}


def test_valid_config_loads(tmp_path: Path) -> None:
    config = load_config(_write(tmp_path, BASE))
    assert config.human_slot_count == 2
    assert config.ai_slot_count == 1
    assert "type" not in config.public_dict()
    assert config.public_dict()["human_slots_required"] == 2


def test_rejects_more_than_three_participants(tmp_path: Path) -> None:
    data = {
        **BASE,
        "experiment": {**BASE["experiment"], "participants_per_session": 4},
        "participants": BASE["participants"]
        + [{"id": "A", "type": "human"}],  # will fail uniqueness / count
    }
    with pytest.raises(ValidationError):
        load_config(_write(tmp_path, data))


def test_rejects_ai_slots_when_agent_disabled(tmp_path: Path) -> None:
    data = {
        **BASE,
        "ai_agent": {**BASE["ai_agent"], "enabled": False},
    }
    with pytest.raises(ValidationError):
        load_config(_write(tmp_path, data))


def test_rejects_unsupported_participant_type(tmp_path: Path) -> None:
    data = {
        **BASE,
        "participants": [
            {"id": "A", "type": "human"},
            {"id": "B", "type": "robot"},
            {"id": "C", "type": "ai"},
        ],
    }
    with pytest.raises(ValidationError):
        load_config(_write(tmp_path, data))


def test_rejects_empty_participants(tmp_path: Path) -> None:
    data = {
        **BASE,
        "experiment": {**BASE["experiment"], "participants_per_session": 1},
        "participants": [],
    }
    with pytest.raises(ValidationError):
        load_config(_write(tmp_path, data))
