"""Discussion message endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import MessageCreateRequest, MessageResponse
from app.services.experiment_engine import experiment_engine
from app.services.session_manager import get_participant_or_404

router = APIRouter()


@router.post(
    "/api/sessions/{session_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_message(
    session_id: UUID,
    body: MessageCreateRequest,
    db: Session = Depends(get_db),
) -> MessageResponse:
    message = await experiment_engine.submit_message(
        db, session_id, body.participant_id, body.content
    )
    participant = get_participant_or_404(db, session_id, body.participant_id)
    return MessageResponse(
        id=message.id,
        session_id=message.session_id,
        participant_id=message.participant_id,
        display_name=participant.display_name,
        round_number=message.round_number,
        content=message.content,
        created_at=message.created_at,
    )
