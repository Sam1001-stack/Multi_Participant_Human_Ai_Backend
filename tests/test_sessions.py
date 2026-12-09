"""Session allocation, waiting room, and start-condition tests."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.config import AppConfig
from app.core.state import ParticipantType, SessionStatus
from app.services.session_manager import create_session, human_slots_filled, join_session


def test_participant_allocation_two_humans_one_ai(db_session, two_humans_one_ai_config: AppConfig):
    session = create_session(db_session, two_humans_one_ai_config)
    assert len(session.participants) == 3
    types = {p.slot_id: p.participant_type for p in session.participants}
    assert types == {"A": "human", "B": "human", "C": "ai"}
    ai = next(p for p in session.participants if p.slot_id == "C")
    assert ai.joined_at is not None
    humans = [p for p in session.participants if p.participant_type == "human"]
    assert all(h.joined_at is None for h in humans)
    assert human_slots_filled(session) == 0


def test_waiting_room_three_humans(db_session, three_humans_config: AppConfig):
    session = create_session(db_session, three_humans_config)
    assert human_slots_filled(session) == 0
    assert three_humans_config.human_slot_count == 3

    for expected_filled in (1, 2, 3):
        session, _ = join_session(db_session, session.id, three_humans_config)
        assert human_slots_filled(session) == expected_filled


def test_start_condition_one_human_two_ai(db_session, one_human_two_ai_config: AppConfig):
    session = create_session(db_session, one_human_two_ai_config)
    assert human_slots_filled(session) == 0
    assert one_human_two_ai_config.human_slot_count == 1
    assert sum(1 for p in session.participants if p.participant_type == ParticipantType.AI.value) == 2

    session, participant = join_session(db_session, session.id, one_human_two_ai_config)
    assert participant.display_name == "Player A"
    assert human_slots_filled(session) == 1
    # Engine start is separate; allocation is ready immediately after one human joins.
    assert session.status == SessionStatus.WAITING.value


def test_prevent_join_when_full(db_session, one_human_two_ai_config: AppConfig):
    session = create_session(db_session, one_human_two_ai_config)
    join_session(db_session, session.id, one_human_two_ai_config)
    with pytest.raises(HTTPException) as exc:
        join_session(db_session, session.id, one_human_two_ai_config)
    assert exc.value.status_code == 409


def test_display_names_are_neutral(db_session, two_humans_one_ai_config: AppConfig):
    session = create_session(db_session, two_humans_one_ai_config)
    names = sorted(p.display_name for p in session.participants)
    assert names == ["Player A", "Player B", "Player C"]
