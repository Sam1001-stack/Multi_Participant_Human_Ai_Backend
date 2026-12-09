"""Session creation, joining, and participant allocation."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import AppConfig, get_config
from app.core.state import ParticipantType, SessionStatus
from app.models import ExperimentSession, Participant


DISPLAY_NAMES = {
    "A": "Player A",
    "B": "Player B",
    "C": "Player C",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def human_slots_filled(session: ExperimentSession) -> int:
    return sum(
        1
        for p in session.participants
        if p.participant_type == ParticipantType.HUMAN.value and p.joined_at is not None
    )


def create_session(db: Session, config: AppConfig | None = None) -> ExperimentSession:
    """
    Create a session and pre-allocate all participant slots.
    AI slots are reserved immediately; human slots wait for joins.
    """
    config = config or get_config()
    session = ExperimentSession(
        status=SessionStatus.WAITING.value,
        current_round=0,
    )
    db.add(session)
    db.flush()

    for slot in sorted(config.participants, key=lambda s: s.id):
        participant = Participant(
            session_id=session.id,
            display_name=DISPLAY_NAMES[slot.id],
            participant_type=slot.type,
            slot_id=slot.id,
            is_connected=False,
            joined_at=_utcnow() if slot.type == ParticipantType.AI.value else None,
        )
        db.add(participant)

    db.commit()
    db.refresh(session)
    return session


def find_joinable_session(db: Session, config: AppConfig | None = None) -> ExperimentSession | None:
    config = config or get_config()
    sessions = (
        db.query(ExperimentSession)
        .filter(ExperimentSession.status == SessionStatus.WAITING.value)
        .order_by(ExperimentSession.created_at.asc())
        .all()
    )
    for session in sessions:
        if human_slots_filled(session) < config.human_slot_count:
            return session
    return None


def join_session(
    db: Session,
    session_id: UUID | None = None,
    config: AppConfig | None = None,
) -> tuple[ExperimentSession, Participant]:
    """
    Join a human participant into an available human slot.
    If session_id is omitted, joins the oldest waiting session with capacity,
    or creates a new session.
    """
    config = config or get_config()

    if session_id is not None:
        session = (
            db.query(ExperimentSession)
            .filter(ExperimentSession.id == session_id)
            .with_for_update()
            .first()
        )
        if session is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    else:
        session = find_joinable_session(db, config)
        if session is None:
            session = create_session(db, config)
            session = (
                db.query(ExperimentSession)
                .filter(ExperimentSession.id == session.id)
                .with_for_update()
                .first()
            )
        else:
            session = (
                db.query(ExperimentSession)
                .filter(ExperimentSession.id == session.id)
                .with_for_update()
                .first()
            )

    assert session is not None

    if session.status != SessionStatus.WAITING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Session is no longer accepting participants.",
        )

    filled = human_slots_filled(session)
    if filled >= config.human_slot_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Session human slots are full.",
        )

    open_human = (
        db.query(Participant)
        .filter(
            Participant.session_id == session.id,
            Participant.participant_type == ParticipantType.HUMAN.value,
            Participant.joined_at.is_(None),
        )
        .order_by(Participant.slot_id.asc())
        .with_for_update()
        .first()
    )
    if open_human is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No open human slots available.",
        )

    open_human.joined_at = _utcnow()
    db.commit()
    db.refresh(session)
    db.refresh(open_human)
    return session, open_human


def get_session_or_404(db: Session, session_id: UUID) -> ExperimentSession:
    session = db.query(ExperimentSession).filter(ExperimentSession.id == session_id).first()
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    return session


def get_participant_or_404(
    db: Session, session_id: UUID, participant_id: UUID
) -> Participant:
    participant = (
        db.query(Participant)
        .filter(Participant.id == participant_id, Participant.session_id == session_id)
        .first()
    )
    if participant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Participant not found in this session.",
        )
    return participant


def require_joined_participant(
    db: Session, session_id: UUID, participant_id: UUID
) -> Participant:
    participant = get_participant_or_404(db, session_id, participant_id)
    if participant.participant_type == ParticipantType.HUMAN.value and participant.joined_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Participant has not joined the session.",
        )
    return participant


def visible_participants(session: ExperimentSession) -> list[Participant]:
    """
    Public participant list never includes participant_type.
    During WAITING, only joined humans are visible so AI allocation cannot be inferred.
    After the experiment starts, all joined participants (human + AI) appear as Players.
    """
    waiting = session.status == SessionStatus.WAITING.value
    visible: list[Participant] = []
    for p in sorted(session.participants, key=lambda x: x.display_name):
        if p.joined_at is None:
            continue
        if waiting and p.participant_type == ParticipantType.AI.value:
            continue
        visible.append(p)
    return visible


def public_session_payload(session: ExperimentSession, config: AppConfig | None = None) -> dict:
    config = config or get_config()
    participants = [
        {
            "id": p.id,
            "display_name": p.display_name,
            "is_connected": p.is_connected,
            "joined_at": p.joined_at,
        }
        for p in visible_participants(session)
    ]
    return {
        "id": session.id,
        "status": session.status,
        "current_round": session.current_round,
        "created_at": session.created_at,
        "started_at": session.started_at,
        "completed_at": session.completed_at,
        "human_slots_required": config.human_slot_count,
        "human_slots_filled": human_slots_filled(session),
        "participants": participants,
    }
