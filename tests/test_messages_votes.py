"""Message validation, duplicate votes, counting, and tie-breaking tests."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.config import AppConfig
from app.core.state import SessionStatus
from app.models import Participant, RoundResult, Vote
from app.services.experiment_engine import ExperimentEngine
from app.services.session_manager import create_session, join_session
from app.services.voting_service import (
    aggregate_combined_totals,
    break_tie,
    calculate_vote_counts,
    determine_decision_maker,
    determine_winner,
)


@pytest.mark.asyncio
async def test_message_rejected_outside_discussion(
    db_session, two_humans_one_ai_config: AppConfig
):
    session = create_session(db_session, two_humans_one_ai_config)
    session, human = join_session(db_session, session.id, two_humans_one_ai_config)
    # Still WAITING — messages not allowed.
    engine = ExperimentEngine()
    engine.config = two_humans_one_ai_config
    with pytest.raises(HTTPException) as exc:
        await engine.submit_message(db_session, session.id, human.id, "hello")
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_duplicate_vote_prevention(db_session, three_humans_config: AppConfig):
    session = create_session(db_session, three_humans_config)
    humans = []
    for _ in range(3):
        session, p = join_session(db_session, session.id, three_humans_config)
        humans.append(p)

    session.status = SessionStatus.VOTING.value
    session.current_round = 1
    db_session.commit()

    engine = ExperimentEngine()
    engine.config = three_humans_config

    voter, cand_a, cand_b = humans
    await engine.submit_vote(db_session, session.id, voter.id, 1, cand_a.id)
    with pytest.raises(HTTPException) as exc:
        await engine.submit_vote(db_session, session.id, voter.id, 1, cand_b.id)
    assert exc.value.status_code == 409


def test_vote_calculation_and_tie_break():
    p_a = Participant(
        id=uuid4(),
        session_id=uuid4(),
        display_name="Player A",
        participant_type="human",
        slot_id="A",
    )
    p_b = Participant(
        id=uuid4(),
        session_id=p_a.session_id,
        display_name="Player B",
        participant_type="human",
        slot_id="B",
    )
    p_c = Participant(
        id=uuid4(),
        session_id=p_a.session_id,
        display_name="Player C",
        participant_type="human",
        slot_id="C",
    )
    participants = [p_a, p_b, p_c]

    votes = [
        Vote(session_id=p_a.session_id, voter_id=p_a.id, candidate_id=p_b.id, round_number=1),
        Vote(session_id=p_a.session_id, voter_id=p_b.id, candidate_id=p_a.id, round_number=1),
        Vote(session_id=p_a.session_id, voter_id=p_c.id, candidate_id=p_a.id, round_number=1),
    ]
    counts = calculate_vote_counts(votes, participants)
    assert counts[str(p_a.id)] == 2
    assert counts[str(p_b.id)] == 1
    assert counts[str(p_c.id)] == 0
    assert determine_winner(counts, participants) == p_a.id

    # Tie between B and C → alphabetical → Player B
    tied_counts = {str(p_a.id): 0, str(p_b.id): 1, str(p_c.id): 1}
    assert determine_winner(tied_counts, participants) == p_b.id
    assert break_tie([p_c.id, p_b.id], participants) == p_b.id


def test_final_decision_maker_combined_totals(db_session, three_humans_config: AppConfig):
    session = create_session(db_session, three_humans_config)
    participants = sorted(session.participants, key=lambda p: p.display_name)
    p_a, p_b, p_c = participants

    db_session.add(
        RoundResult(
            session_id=session.id,
            round_number=1,
            vote_counts={str(p_a.id): 2, str(p_b.id): 1, str(p_c.id): 0},
            winner_id=p_a.id,
            created_at=datetime.now(timezone.utc),
        )
    )
    db_session.add(
        RoundResult(
            session_id=session.id,
            round_number=2,
            vote_counts={str(p_a.id): 0, str(p_b.id): 2, str(p_c.id): 1},
            winner_id=p_b.id,
            created_at=datetime.now(timezone.utc),
        )
    )
    db_session.commit()

    totals = aggregate_combined_totals(db_session, session.id, participants)
    assert totals[str(p_a.id)] == 2
    assert totals[str(p_b.id)] == 3
    assert totals[str(p_c.id)] == 1
    assert determine_decision_maker(db_session, session.id, participants) == p_b.id
