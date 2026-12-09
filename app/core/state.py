"""Experiment session status values."""

from enum import Enum


class SessionStatus(str, Enum):
    WAITING = "WAITING"
    DISCUSSION = "DISCUSSION"
    VOTING = "VOTING"
    RESULTS = "RESULTS"
    COMPLETED = "COMPLETED"


class ParticipantType(str, Enum):
    HUMAN = "human"
    AI = "ai"
