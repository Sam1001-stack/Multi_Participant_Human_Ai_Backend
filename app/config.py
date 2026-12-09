"""YAML configuration loading and validation."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


SUPPORTED_PARTICIPANT_TYPES = {"human", "ai"}
SUPPORTED_MESSAGE_STRATEGIES = {"rule_based"}
MAX_PARTICIPANTS = 3
MIN_PARTICIPANTS = 1

# Resolve config relative to the backend package root
BACKEND_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = BACKEND_ROOT / "config.yml"


class ExperimentSettings(BaseModel):
    name: str = "Group Decision Experiment"
    participants_per_session: int = Field(default=3, ge=1, le=3)
    discussion_rounds: int = Field(default=2, ge=1)
    round_duration_seconds: int = Field(default=60, ge=1)
    voting_enabled: bool = True
    reveal_results_after_each_round: bool = True
    results_transition_seconds: int = Field(default=5, ge=1)
    prevent_self_voting: bool = True


class ParticipantSlot(BaseModel):
    id: Literal["A", "B", "C"]
    type: Literal["human", "ai"]


class AIAgentSettings(BaseModel):
    enabled: bool = True
    response_delay_seconds: float = Field(default=3.0, ge=0)
    message_strategy: Literal["rule_based"] = "rule_based"


class AppConfig(BaseModel):
    experiment: ExperimentSettings
    participants: list[ParticipantSlot]
    ai_agent: AIAgentSettings

    @field_validator("participants")
    @classmethod
    def validate_participants(cls, value: list[ParticipantSlot]) -> list[ParticipantSlot]:
        if len(value) < MIN_PARTICIPANTS:
            raise ValueError("At least one participant slot is required.")
        if len(value) > MAX_PARTICIPANTS:
            raise ValueError(f"At most {MAX_PARTICIPANTS} participant slots are allowed.")

        ids = [slot.id for slot in value]
        if len(ids) != len(set(ids)):
            raise ValueError("Participant slot IDs must be unique.")

        for slot in value:
            if slot.type not in SUPPORTED_PARTICIPANT_TYPES:
                raise ValueError(f"Unsupported participant type: {slot.type}")

        return value

    @model_validator(mode="after")
    def validate_consistency(self) -> "AppConfig":
        if self.experiment.participants_per_session != len(self.participants):
            raise ValueError(
                "experiment.participants_per_session must equal the number of participant slots."
            )

        ai_slots = [p for p in self.participants if p.type == "ai"]
        if ai_slots and not self.ai_agent.enabled:
            raise ValueError("AI participant slots require ai_agent.enabled to be true.")

        if self.ai_agent.message_strategy not in SUPPORTED_MESSAGE_STRATEGIES:
            raise ValueError(
                f"Unsupported AI message strategy: {self.ai_agent.message_strategy}"
            )

        return self

    @property
    def human_slot_count(self) -> int:
        return sum(1 for p in self.participants if p.type == "human")

    @property
    def ai_slot_count(self) -> int:
        return sum(1 for p in self.participants if p.type == "ai")

    def public_dict(self) -> dict[str, Any]:
        """Safe public parameters — never includes participant types."""
        return {
            "name": self.experiment.name,
            "participants_per_session": self.experiment.participants_per_session,
            "discussion_rounds": self.experiment.discussion_rounds,
            "round_duration_seconds": self.experiment.round_duration_seconds,
            "voting_enabled": self.experiment.voting_enabled,
            "reveal_results_after_each_round": self.experiment.reveal_results_after_each_round,
            "results_transition_seconds": self.experiment.results_transition_seconds,
            "prevent_self_voting": self.experiment.prevent_self_voting,
            "human_slots_required": self.human_slot_count,
        }


def load_config(path: Path | str | None = None) -> AppConfig:
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}

    return AppConfig.model_validate(raw)


@lru_cache
def get_config() -> AppConfig:
    env_path = os.getenv("CONFIG_PATH")
    return load_config(env_path) if env_path else load_config()


def reload_config(path: Path | str | None = None) -> AppConfig:
    """Clear cache and reload YAML. Used by tests and local config switching."""
    get_config.cache_clear()
    if path:
        return load_config(path)
    return get_config()
