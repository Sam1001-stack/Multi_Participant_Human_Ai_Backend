"""Session create/join/state endpoints and WebSocket."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import DEFAULT_CONFIG_PATH, get_config, reload_config
from app.core.state import SessionStatus
from app.database import get_db
from app.schemas import (
    CreateSessionResponse,
    JoinSessionRequest,
    JoinSessionResponse,
    ParticipantPublic,
    PublicConfigResponse,
    SessionPublic,
)
from app.services.experiment_engine import experiment_engine
from app.services.session_manager import (
    create_session,
    get_participant_or_404,
    get_session_or_404,
    human_slots_filled,
    join_session,
)
from app.services.websocket_manager import ws_manager

logger = logging.getLogger(__name__)
router = APIRouter()


class SwitchConfigRequest(BaseModel):
    """Local/dev helper: copy a named YAML into config.yml and reload."""

    profile: str = Field(
        description="Config profile name under backend/configs/, e.g. three_humans"
    )


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/api/config", response_model=PublicConfigResponse)
def public_config() -> PublicConfigResponse:
    return PublicConfigResponse(**get_config().public_dict())


@router.post("/api/admin/switch-config", response_model=PublicConfigResponse)
def switch_config(body: SwitchConfigRequest) -> PublicConfigResponse:
    """
    Switch experiment condition by profile YAML.
    Enabled only when ALLOW_CONFIG_RELOAD=true (local validation / assessment demos).
    """
    if os.getenv("ALLOW_CONFIG_RELOAD", "").lower() not in {"1", "true", "yes"}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    safe = body.profile.strip().replace("\\", "/").split("/")[-1]
    if not safe or ".." in safe:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid profile.")

    source = Path(__file__).resolve().parents[2] / "configs" / f"{safe}.yml"
    if not source.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Config profile not found.")

    shutil.copyfile(source, DEFAULT_CONFIG_PATH)
    config = reload_config()
    experiment_engine.refresh_config()
    logger.info("Switched config profile to %s (humans=%s ais=%s)", safe, config.human_slot_count, config.ai_slot_count)
    return PublicConfigResponse(**config.public_dict())


@router.post("/api/sessions", response_model=CreateSessionResponse, status_code=status.HTTP_201_CREATED)
def create_experiment_session(db: Session = Depends(get_db)) -> CreateSessionResponse:
    config = get_config()
    session = create_session(db, config)
    return CreateSessionResponse(
        session_id=session.id,
        status=session.status,
        human_slots_required=config.human_slot_count,
        human_slots_filled=human_slots_filled(session),
    )


@router.post("/api/sessions/join", response_model=JoinSessionResponse)
async def join_experiment_session(
    body: JoinSessionRequest,
    db: Session = Depends(get_db),
) -> JoinSessionResponse:
    config = get_config()
    session, participant = join_session(db, body.session_id, config)
    filled = human_slots_filled(session)

    await ws_manager.broadcast(
        session.id,
        {
            "type": "participant_joined",
            "payload": {
                "session_id": str(session.id),
                "participant_id": str(participant.id),
                "display_name": participant.display_name,
                "human_slots_required": config.human_slot_count,
                "human_slots_filled": filled,
            },
        },
    )

    # Start automatically when human requirement is satisfied.
    await experiment_engine.maybe_start_experiment(session.id)

    # Refresh after possible status change.
    db.refresh(session)
    return JoinSessionResponse(
        session_id=session.id,
        participant_id=participant.id,
        display_name=participant.display_name,
        status=session.status,
        human_slots_required=config.human_slot_count,
        human_slots_filled=human_slots_filled(session),
    )


@router.get("/api/sessions/{session_id}", response_model=SessionPublic)
def get_session(
    session_id: UUID,
    participant_id: UUID | None = None,
    db: Session = Depends(get_db),
) -> SessionPublic:
    get_session_or_404(db, session_id)
    payload = experiment_engine.build_client_sync_payload(db, session_id, participant_id)
    return SessionPublic(**payload)


@router.get("/api/sessions/{session_id}/participants", response_model=list[ParticipantPublic])
def list_participants(session_id: UUID, db: Session = Depends(get_db)) -> list[ParticipantPublic]:
    from app.services.session_manager import visible_participants

    session = get_session_or_404(db, session_id)
    return [
        ParticipantPublic(
            id=p.id,
            display_name=p.display_name,
            is_connected=p.is_connected,
            joined_at=p.joined_at,
        )
        for p in visible_participants(session)
    ]


@router.websocket("/ws/{session_id}/{participant_id}")
async def session_websocket(
    websocket: WebSocket,
    session_id: UUID,
    participant_id: UUID,
) -> None:
    # Use a short-lived DB session for auth, then rely on connection manager.
    from app.database import SessionLocal

    db = SessionLocal()
    accepted = False
    try:
        try:
            get_session_or_404(db, session_id)
            participant = get_participant_or_404(db, session_id, participant_id)
            if participant.joined_at is None:
                await websocket.close(code=4404)
                return
        except HTTPException as exc:
            code = 4410 if exc.status_code == 410 else 4404
            await websocket.close(code=code)
            return

        await ws_manager.connect(websocket, session_id, participant_id)
        accepted = True
        participant.is_connected = True
        db.commit()

        # Full catch-up snapshot so clients that missed broadcasts still sync.
        sync_payload = experiment_engine.build_client_sync_payload(db, session_id, participant_id)
        await websocket.send_json(
            {"type": "session_state", "payload": jsonable_encoder(sync_payload)}
        )

        session = get_session_or_404(db, session_id)
        if session.status == SessionStatus.DISCUSSION.value:
            deadline = experiment_engine.get_discussion_deadline(session_id)
            duration = get_config().experiment.round_duration_seconds
            await websocket.send_json(
                {
                    "type": "round_started",
                    "payload": {
                        "round_number": session.current_round,
                        "phase": SessionStatus.DISCUSSION.value,
                        "duration_seconds": duration,
                        "ends_at": deadline.isoformat() if deadline else None,
                    },
                }
            )
        elif session.status == SessionStatus.WAITING.value:
            config = get_config()
            await websocket.send_json(
                {
                    "type": "waiting_room_update",
                    "payload": {
                        "human_slots_required": config.human_slot_count,
                        "human_slots_filled": human_slots_filled(session),
                        "status": session.status,
                        "current_round": session.current_round,
                    },
                }
            )

        try:
            while True:
                # Keep-alive / client pings. We ignore payload content.
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            removed = ws_manager.disconnect(session_id, participant_id, websocket=websocket)
            if removed:
                participant.is_connected = False
                db.commit()
                await ws_manager.broadcast(
                    session_id,
                    {
                        "type": "participant_left",
                        "payload": {
                            "participant_id": str(participant_id),
                            "display_name": participant.display_name,
                        },
                    },
                )
    except Exception:  # noqa: BLE001
        logger.exception("WebSocket error session=%s participant=%s", session_id, participant_id)
        if accepted:
            ws_manager.disconnect(session_id, participant_id, websocket=websocket)
    finally:
        db.close()
