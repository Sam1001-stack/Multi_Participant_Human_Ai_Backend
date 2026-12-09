"""Vote counting, winners, and deterministic tie-breaking."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.models import Participant, RoundResult, Vote


def calculate_vote_counts(
    votes: list[Vote], participants: list[Participant]
) -> dict[str, int]:
    """Return mapping of participant_id (str) -> vote count."""
    counts: dict[str, int] = {str(p.id): 0 for p in participants}
    for vote in votes:
        key = str(vote.candidate_id)
        if key in counts:
            counts[key] += 1
    return counts


def break_tie(participant_ids: list[UUID], participants: list[Participant]) -> UUID:
    """
    Deterministic tie-break: alphabetical order by neutral display name
    (Player A, Player B, Player C). Documented in README.
    """
    by_id = {p.id: p for p in participants}
    tied = [by_id[pid] for pid in participant_ids if pid in by_id]
    if not tied:
        raise ValueError("No participants available for tie-breaking.")
    winner = sorted(tied, key=lambda p: p.display_name)[0]
    return winner.id


def determine_winner(
    vote_counts: dict[str, int], participants: list[Participant]
) -> UUID:
    if not vote_counts:
        # No votes — fall back to alphabetical display name.
        return sorted(participants, key=lambda p: p.display_name)[0].id

    max_votes = max(vote_counts.values())
    tied_ids = [UUID(pid) for pid, count in vote_counts.items() if count == max_votes]
    if len(tied_ids) == 1:
        return tied_ids[0]
    return break_tie(tied_ids, participants)


def aggregate_combined_totals(
    db: Session, session_id: UUID, participants: list[Participant]
) -> dict[str, int]:
    """Sum vote counts across all stored round results."""
    totals: dict[str, int] = {str(p.id): 0 for p in participants}
    results = (
        db.query(RoundResult)
        .filter(RoundResult.session_id == session_id)
        .order_by(RoundResult.round_number.asc())
        .all()
    )
    for result in results:
        for pid, count in (result.vote_counts or {}).items():
            if pid in totals:
                totals[pid] += int(count)
    return totals


def determine_decision_maker(
    db: Session, session_id: UUID, participants: list[Participant]
) -> UUID:
    totals = aggregate_combined_totals(db, session_id, participants)
    return determine_winner(totals, participants)


def votes_submitted_count(db: Session, session_id: UUID, round_number: int) -> int:
    return (
        db.query(Vote)
        .filter(Vote.session_id == session_id, Vote.round_number == round_number)
        .count()
    )


def get_round_votes(db: Session, session_id: UUID, round_number: int) -> list[Vote]:
    return (
        db.query(Vote)
        .filter(Vote.session_id == session_id, Vote.round_number == round_number)
        .all()
    )


def build_vote_count_payload(
    vote_counts: dict[str, int], participants: list[Participant]
) -> list[dict]:
    by_id = {str(p.id): p for p in participants}
    payload = []
    for pid, count in sorted(
        vote_counts.items(),
        key=lambda item: by_id[item[0]].display_name if item[0] in by_id else item[0],
    ):
        participant = by_id.get(pid)
        if participant is None:
            continue
        payload.append(
            {
                "participant_id": pid,
                "display_name": participant.display_name,
                "votes": count,
            }
        )
    return payload
