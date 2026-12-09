"""Voting endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import VoteCreateRequest, VoteSubmittedResponse
from app.services.experiment_engine import experiment_engine

router = APIRouter()


@router.post("/api/sessions/{session_id}/vote", response_model=VoteSubmittedResponse)
async def submit_vote(
    session_id: UUID,
    body: VoteCreateRequest,
    db: Session = Depends(get_db),
) -> VoteSubmittedResponse:
    result = await experiment_engine.submit_vote(
        db,
        session_id,
        body.participant_id,
        body.round_number,
        body.candidate_id,
    )
    return VoteSubmittedResponse(**result)
