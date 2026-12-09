"""Backend-controlled experiment state machine and timers."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import AppConfig, get_config
from app.core.state import ParticipantType, SessionStatus
from app.database import SessionLocal
from app.models import Message, RoundResult, Vote
from app.services.ai_agent import RuleBasedAIAgent, build_ai_agent
from app.services.session_manager import (
    get_participant_or_404,
    get_session_or_404,
    human_slots_filled,
    require_joined_participant,
)
from app.services.voting_service import (
    build_vote_count_payload,
    determine_decision_maker,
    determine_winner,
    get_round_votes,
    votes_submitted_count,
    calculate_vote_counts,
)
from app.services.websocket_manager import ws_manager

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ExperimentEngine:
    def __init__(self) -> None:
        self._timers: dict[str, asyncio.Task] = {}
        self._ai_tasks: dict[str, list[asyncio.Task]] = {}
        self._discussion_deadline: dict[UUID, datetime] = {}
        self._lock = asyncio.Lock()
        self.config: AppConfig = get_config()
        self.ai_agent: RuleBasedAIAgent = build_ai_agent(self.config)

    def refresh_config(self) -> None:
        self.config = get_config()
        self.ai_agent = build_ai_agent(self.config)

    def _timer_key(self, session_id: UUID, label: str) -> str:
        return f"{session_id}:{label}"

    def cancel_session_tasks(self, session_id: UUID) -> None:
        prefix = f"{session_id}:"
        for key, task in list(self._timers.items()):
            if key.startswith(prefix):
                task.cancel()
                self._timers.pop(key, None)
        for key, tasks in list(self._ai_tasks.items()):
            if key.startswith(str(session_id)):
                for task in tasks:
                    task.cancel()
                self._ai_tasks.pop(key, None)
        self._discussion_deadline.pop(session_id, None)

    def get_discussion_deadline(self, session_id: UUID) -> datetime | None:
        return self._discussion_deadline.get(session_id)

    def build_client_sync_payload(
        self, db: Session, session_id: UUID, participant_id: UUID | None = None
    ) -> dict:
        """Snapshot used on WebSocket connect / REST so late joiners catch up."""
        from app.services.session_manager import public_session_payload

        session = get_session_or_404(db, session_id)
        config = self.config
        payload = public_session_payload(session, config)
        payload["total_rounds"] = config.experiment.discussion_rounds
        payload["participants_per_session"] = config.experiment.participants_per_session
        payload["allow_self_vote"] = not config.experiment.prevent_self_voting
        payload["round_duration_seconds"] = config.experiment.round_duration_seconds

        deadline = self._discussion_deadline.get(session_id)
        if session.status == SessionStatus.DISCUSSION.value and deadline is not None:
            payload["round_ends_at"] = deadline.isoformat()
        else:
            payload["round_ends_at"] = None

        messages = (
            db.query(Message)
            .filter(
                Message.session_id == session_id,
                Message.round_number == session.current_round,
            )
            .order_by(Message.created_at.asc())
            .all()
        )
        participants_by_id = {p.id: p for p in session.participants}
        payload["messages"] = [
            {
                "id": str(m.id),
                "sender": participants_by_id[m.participant_id].display_name
                if m.participant_id in participants_by_id
                else "Unknown",
                "message": m.content,
                "timestamp": m.created_at.isoformat() if m.created_at else _utcnow().isoformat(),
            }
            for m in messages
        ]

        if participant_id is not None:
            voted = (
                db.query(Vote.round_number)
                .filter(Vote.session_id == session_id, Vote.voter_id == participant_id)
                .all()
            )
            payload["voted_rounds"] = [row[0] for row in voted]
        else:
            payload["voted_rounds"] = []

        return payload

    def _schedule(self, session_id: UUID, label: str, coro) -> None:
        key = self._timer_key(session_id, label)
        old = self._timers.pop(key, None)
        if old and not old.done():
            old.cancel()

        async def runner() -> None:
            try:
                await coro
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("Timer task failed session=%s label=%s", session_id, label)
            finally:
                self._timers.pop(key, None)

        self._timers[key] = asyncio.create_task(runner())

    async def maybe_start_experiment(self, session_id: UUID) -> bool:
        """Start when required humans have joined. Returns True if started."""
        async with self._lock:
            db = SessionLocal()
            try:
                session = get_session_or_404(db, session_id)
                if session.status != SessionStatus.WAITING.value:
                    return False
                if human_slots_filled(session) < self.config.human_slot_count:
                    await ws_manager.broadcast(
                        session_id,
                        {
                            "type": "waiting_room_update",
                            "payload": {
                                "human_slots_required": self.config.human_slot_count,
                                "human_slots_filled": human_slots_filled(session),
                                "status": session.status,
                            },
                        },
                    )
                    return False

                session.status = SessionStatus.DISCUSSION.value
                session.current_round = 1
                session.started_at = _utcnow()
                db.commit()

                await ws_manager.broadcast(
                    session_id,
                    {
                        "type": "experiment_started",
                        "payload": {
                            "session_id": str(session_id),
                            "current_round": 1,
                            "status": SessionStatus.DISCUSSION.value,
                        },
                    },
                )
            finally:
                db.close()

        await self._begin_discussion(session_id, round_number=1)
        return True

    async def _begin_discussion(self, session_id: UUID, round_number: int) -> None:
        db = SessionLocal()
        try:
            session = get_session_or_404(db, session_id)
            session.status = SessionStatus.DISCUSSION.value
            session.current_round = round_number
            db.commit()
        finally:
            db.close()

        duration = self.config.experiment.round_duration_seconds
        ends_at = _utcnow().timestamp() + duration
        deadline = datetime.fromtimestamp(ends_at, tz=timezone.utc)
        self._discussion_deadline[session_id] = deadline
        await ws_manager.broadcast(
            session_id,
            {
                "type": "round_started",
                "payload": {
                    "round_number": round_number,
                    "phase": SessionStatus.DISCUSSION.value,
                    "duration_seconds": duration,
                    "ends_at": deadline.isoformat(),
                },
            },
        )
        self._schedule_ai_discussion(session_id, round_number)
        self._schedule(
            session_id,
            f"discussion-{round_number}",
            self._end_discussion_after_delay(session_id, round_number, duration),
        )

    async def _end_discussion_after_delay(
        self, session_id: UUID, round_number: int, delay: int
    ) -> None:
        await asyncio.sleep(delay)
        await self.end_discussion(session_id, round_number)

    async def end_discussion(self, session_id: UUID, round_number: int) -> None:
        async with self._lock:
            db = SessionLocal()
            try:
                session = get_session_or_404(db, session_id)
                if (
                    session.status != SessionStatus.DISCUSSION.value
                    or session.current_round != round_number
                ):
                    return
                session.status = SessionStatus.VOTING.value
                db.commit()
            finally:
                db.close()

        self._discussion_deadline.pop(session_id, None)

        # Cancel pending AI messages for this round.
        ai_key = f"{session_id}:ai:{round_number}"
        for task in self._ai_tasks.pop(ai_key, []):
            task.cancel()

        await ws_manager.broadcast(
            session_id,
            {
                "type": "round_ended",
                "payload": {
                    "round_number": round_number,
                    "phase": SessionStatus.DISCUSSION.value,
                },
            },
        )
        await ws_manager.broadcast(
            session_id,
            {
                "type": "voting_started",
                "payload": {
                    "round_number": round_number,
                    "phase": SessionStatus.VOTING.value,
                },
            },
        )
        self._schedule_ai_votes(session_id, round_number)

    def _schedule_ai_discussion(self, session_id: UUID, round_number: int) -> None:
        if not self.config.ai_agent.enabled or self.config.ai_slot_count == 0:
            return

        async def run_ai() -> None:
            delay = self.ai_agent.response_delay_seconds
            # Stagger first message slightly after round start.
            await asyncio.sleep(delay)
            await self._ai_post_message(session_id, round_number)
            # Optional second message later in the round.
            await asyncio.sleep(max(delay, 1.0) * 2)
            await self._ai_post_message(session_id, round_number)

        key = f"{session_id}:ai:{round_number}"
        task = asyncio.create_task(run_ai())
        self._ai_tasks.setdefault(key, []).append(task)

    async def _ai_post_message(self, session_id: UUID, round_number: int) -> None:
        db = SessionLocal()
        try:
            session = get_session_or_404(db, session_id)
            if (
                session.status != SessionStatus.DISCUSSION.value
                or session.current_round != round_number
            ):
                return

            ai_participants = [
                p
                for p in session.participants
                if p.participant_type == ParticipantType.AI.value
            ]
            for ai in sorted(ai_participants, key=lambda p: p.display_name):
                content = self.ai_agent.generate_message(db, session_id, ai, round_number)
                if not content:
                    continue
                message = Message(
                    session_id=session_id,
                    participant_id=ai.id,
                    round_number=round_number,
                    content=content,
                )
                db.add(message)
                db.commit()
                db.refresh(message)
                await ws_manager.broadcast(
                    session_id,
                    {
                        "type": "new_message",
                        "payload": {
                            "id": str(message.id),
                            "session_id": str(session_id),
                            "participant_id": str(ai.id),
                            "display_name": ai.display_name,
                            "round_number": round_number,
                            "content": content,
                            "created_at": message.created_at.isoformat(),
                        },
                    },
                )
                # Stagger multiple AIs.
                await asyncio.sleep(self.ai_agent.response_delay_seconds)
        except Exception:  # noqa: BLE001
            logger.exception("AI discussion message failed session=%s", session_id)
        finally:
            db.close()

    def _schedule_ai_votes(self, session_id: UUID, round_number: int) -> None:
        if not self.config.ai_agent.enabled or self.config.ai_slot_count == 0:
            return

        async def run_votes() -> None:
            await asyncio.sleep(self.ai_agent.response_delay_seconds)
            db = SessionLocal()
            try:
                session = get_session_or_404(db, session_id)
                if session.status != SessionStatus.VOTING.value:
                    return
                participants = list(session.participants)
                for ai in sorted(
                    [p for p in participants if p.participant_type == ParticipantType.AI.value],
                    key=lambda p: p.display_name,
                ):
                    existing = (
                        db.query(Vote)
                        .filter(
                            Vote.session_id == session_id,
                            Vote.voter_id == ai.id,
                            Vote.round_number == round_number,
                        )
                        .first()
                    )
                    if existing:
                        continue
                    candidate = self.ai_agent.choose_vote_candidate(
                        participants,
                        ai,
                        self.config.experiment.prevent_self_voting,
                    )
                    vote = Vote(
                        session_id=session_id,
                        voter_id=ai.id,
                        candidate_id=candidate.id,
                        round_number=round_number,
                    )
                    db.add(vote)
                    try:
                        db.commit()
                    except IntegrityError:
                        db.rollback()
                        continue
                    await ws_manager.broadcast(
                        session_id,
                        {
                            "type": "vote_submitted",
                            "payload": {
                                "round_number": round_number,
                                "votes_submitted": votes_submitted_count(
                                    db, session_id, round_number
                                ),
                                "votes_required": len(participants),
                            },
                        },
                    )
                await self.maybe_finalize_round(session_id, round_number, db=db)
            finally:
                db.close()

        key = f"{session_id}:ai-vote:{round_number}"
        task = asyncio.create_task(run_votes())
        self._ai_tasks.setdefault(key, []).append(task)

    async def submit_message(
        self, db: Session, session_id: UUID, participant_id: UUID, content: str
    ) -> Message:
        session = get_session_or_404(db, session_id)
        participant = require_joined_participant(db, session_id, participant_id)

        if session.status != SessionStatus.DISCUSSION.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Messages are only allowed during the DISCUSSION phase.",
            )

        text = content.strip()
        if not text:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Message content cannot be empty.",
            )

        message = Message(
            session_id=session_id,
            participant_id=participant.id,
            round_number=session.current_round,
            content=text,
        )
        db.add(message)
        db.commit()
        db.refresh(message)

        await ws_manager.broadcast(
            session_id,
            {
                "type": "new_message",
                "payload": {
                    "id": str(message.id),
                    "session_id": str(session_id),
                    "participant_id": str(participant.id),
                    "display_name": participant.display_name,
                    "round_number": message.round_number,
                    "content": message.content,
                    "created_at": message.created_at.isoformat(),
                },
            },
        )
        return message

    async def submit_vote(
        self,
        db: Session,
        session_id: UUID,
        participant_id: UUID,
        round_number: int,
        candidate_id: UUID,
    ) -> dict:
        session = get_session_or_404(db, session_id)
        voter = require_joined_participant(db, session_id, participant_id)

        if session.status != SessionStatus.VOTING.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Votes are only allowed during the VOTING phase.",
            )
        if round_number != session.current_round:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="round_number does not match the current voting round.",
            )

        candidate = get_participant_or_404(db, session_id, candidate_id)
        if self.config.experiment.prevent_self_voting and candidate.id == voter.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Self-voting is not allowed.",
            )

        existing = (
            db.query(Vote)
            .filter(
                Vote.session_id == session_id,
                Vote.voter_id == voter.id,
                Vote.round_number == round_number,
            )
            .first()
        )
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Participant has already voted in this round.",
            )

        vote = Vote(
            session_id=session_id,
            voter_id=voter.id,
            candidate_id=candidate.id,
            round_number=round_number,
        )
        db.add(vote)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Participant has already voted in this round.",
            ) from exc

        submitted = votes_submitted_count(db, session_id, round_number)
        required = len(session.participants)

        await ws_manager.broadcast(
            session_id,
            {
                "type": "vote_submitted",
                "payload": {
                    "round_number": round_number,
                    "votes_submitted": submitted,
                    "votes_required": required,
                },
            },
        )

        await self.maybe_finalize_round(session_id, round_number, db=db)

        # Re-read counts in case the round just finalized.
        submitted = votes_submitted_count(db, session_id, round_number)
        return {
            "session_id": session_id,
            "round_number": round_number,
            "votes_submitted": submitted,
            "votes_required": required,
            "message": "Vote recorded.",
        }

    async def maybe_finalize_round(
        self,
        session_id: UUID,
        round_number: int,
        db: Session | None = None,
    ) -> None:
        owns_db = db is None
        payload: dict | None = None

        async with self._lock:
            if owns_db:
                db = SessionLocal()
            assert db is not None
            try:
                session = get_session_or_404(db, session_id)
                if (
                    session.status != SessionStatus.VOTING.value
                    or session.current_round != round_number
                ):
                    return

                participants = list(session.participants)
                submitted = votes_submitted_count(db, session_id, round_number)
                if submitted < len(participants):
                    return

                votes = get_round_votes(db, session_id, round_number)
                vote_counts = calculate_vote_counts(votes, participants)
                winner_id = determine_winner(vote_counts, participants)

                result = RoundResult(
                    session_id=session_id,
                    round_number=round_number,
                    vote_counts=vote_counts,
                    winner_id=winner_id,
                )
                db.add(result)
                session.status = SessionStatus.RESULTS.value
                db.commit()
                db.refresh(result)

                winner = next(p for p in participants if p.id == winner_id)
                payload = {
                    "round_number": round_number,
                    "vote_counts": build_vote_count_payload(vote_counts, participants),
                    "winner_id": str(winner_id),
                    "winner_display_name": winner.display_name,
                }
            finally:
                if owns_db:
                    db.close()

        if payload is None:
            return

        await ws_manager.broadcast(
            session_id,
            {"type": "results_released", "payload": payload},
        )

        total_rounds = self.config.experiment.discussion_rounds
        if round_number < total_rounds:
            transition = self.config.experiment.results_transition_seconds
            self._schedule(
                session_id,
                f"transition-{round_number}",
                self._transition_to_next_round(session_id, round_number, transition),
            )
        else:
            await self._complete_experiment(session_id, db=None if owns_db else db)

    async def _transition_to_next_round(
        self, session_id: UUID, finished_round: int, delay: int
    ) -> None:
        await asyncio.sleep(delay)
        await self._begin_discussion(session_id, round_number=finished_round + 1)

    async def _complete_experiment(
        self, session_id: UUID, db: Session | None = None
    ) -> None:
        owns_db = db is None
        if owns_db:
            db = SessionLocal()
        assert db is not None
        try:
            session = get_session_or_404(db, session_id)
            participants = list(session.participants)
            decision_maker_id = determine_decision_maker(db, session_id, participants)
            decision_maker = next(p for p in participants if p.id == decision_maker_id)
            session.status = SessionStatus.COMPLETED.value
            session.completed_at = _utcnow()
            db.commit()

            await ws_manager.broadcast(
                session_id,
                {
                    "type": "experiment_completed",
                    "payload": {
                        "session_id": str(session_id),
                        "decision_maker_id": str(decision_maker_id),
                        "decision_maker_display_name": decision_maker.display_name,
                        "status": SessionStatus.COMPLETED.value,
                    },
                },
            )
        finally:
            if owns_db:
                db.close()
            self.cancel_session_tasks(session_id)

    def get_results(self, db: Session, session_id: UUID) -> dict:
        session = get_session_or_404(db, session_id)
        if session.status not in {
            SessionStatus.RESULTS.value,
            SessionStatus.COMPLETED.value,
            SessionStatus.DISCUSSION.value,
            SessionStatus.VOTING.value,
        }:
            # Allow fetching released rounds even mid-experiment after round 1.
            pass

        participants = {p.id: p for p in session.participants}
        results = (
            db.query(RoundResult)
            .filter(RoundResult.session_id == session_id)
            .order_by(RoundResult.round_number.asc())
            .all()
        )

        # Only expose results that have been released (stored).
        rounds = []
        for result in results:
            winner = participants.get(result.winner_id)
            rounds.append(
                {
                    "round_number": result.round_number,
                    "vote_counts": build_vote_count_payload(
                        {k: int(v) for k, v in (result.vote_counts or {}).items()},
                        list(session.participants),
                    ),
                    "winner_id": result.winner_id,
                    "winner_display_name": winner.display_name if winner else "Unknown",
                    "created_at": result.created_at,
                }
            )

        decision_maker_id = None
        decision_maker_name = None
        if session.status == SessionStatus.COMPLETED.value and results:
            decision_maker_id = determine_decision_maker(db, session_id, list(session.participants))
            dm = participants.get(decision_maker_id)
            decision_maker_name = dm.display_name if dm else None

        if not rounds and session.status == SessionStatus.WAITING.value:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No results available yet.",
            )

        return {
            "session_id": session_id,
            "status": session.status,
            "rounds": rounds,
            "decision_maker_id": decision_maker_id,
            "decision_maker_display_name": decision_maker_name,
        }


experiment_engine = ExperimentEngine()
