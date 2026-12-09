"""Pydantic request/response schemas. Never expose participant_type."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "ok"


class PublicConfigResponse(BaseModel):
    name: str
    participants_per_session: int
    discussion_rounds: int
    round_duration_seconds: int
    voting_enabled: bool
    reveal_results_after_each_round: bool
    results_transition_seconds: int
    prevent_self_voting: bool
    human_slots_required: int


class CreateSessionResponse(BaseModel):
    session_id: UUID
    status: str
    human_slots_required: int
    human_slots_filled: int


class JoinSessionRequest(BaseModel):
    session_id: UUID | None = None


class JoinSessionResponse(BaseModel):
    session_id: UUID
    participant_id: UUID
    display_name: str
    status: str
    human_slots_required: int
    human_slots_filled: int


class ParticipantPublic(BaseModel):
    id: UUID
    display_name: str
    is_connected: bool
    joined_at: datetime | None = None

    model_config = {"from_attributes": True}


class SessionMessagePublic(BaseModel):
    id: str
    sender: str
    message: str
    timestamp: str


class SessionPublic(BaseModel):
    id: UUID
    status: str
    current_round: int
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    human_slots_required: int
    human_slots_filled: int
    participants: list[ParticipantPublic] = Field(default_factory=list)
    total_rounds: int | None = None
    participants_per_session: int | None = None
    allow_self_vote: bool | None = None
    round_duration_seconds: int | None = None
    round_ends_at: str | None = None
    messages: list[SessionMessagePublic] = Field(default_factory=list)
    voted_rounds: list[int] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class MessageCreateRequest(BaseModel):
    participant_id: UUID
    content: str = Field(min_length=1, max_length=2000)


class MessageResponse(BaseModel):
    id: UUID
    session_id: UUID
    participant_id: UUID
    display_name: str
    round_number: int
    content: str
    created_at: datetime

    model_config = {"from_attributes": True}


class VoteCreateRequest(BaseModel):
    participant_id: UUID
    round_number: int = Field(ge=1)
    candidate_id: UUID


class VoteSubmittedResponse(BaseModel):
    session_id: UUID
    round_number: int
    votes_submitted: int
    votes_required: int
    message: str = "Vote recorded."


class VoteCountEntry(BaseModel):
    participant_id: UUID
    display_name: str
    votes: int


class RoundResultResponse(BaseModel):
    round_number: int
    vote_counts: list[VoteCountEntry]
    winner_id: UUID
    winner_display_name: str
    created_at: datetime


class ResultsResponse(BaseModel):
    session_id: UUID
    status: str
    rounds: list[RoundResultResponse]
    decision_maker_id: UUID | None = None
    decision_maker_display_name: str | None = None


class ErrorResponse(BaseModel):
    detail: str


class WSEvent(BaseModel):
    type: str
    payload: dict = Field(default_factory=dict)
