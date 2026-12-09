"""Lightweight rule-based AI participant — no external LLM required."""

from __future__ import annotations

import random
from uuid import UUID

from sqlalchemy.orm import Session

from app.config import AppConfig
from app.models import Message, Participant


DISCUSSION_TOPIC = (
    "As a group, discuss who should be the Decision Maker for a shared resource allocation task."
)

ROUND_TEMPLATES = {
    1: [
        "I think we should pick someone who listens carefully and weighs trade-offs.",
        "Fairness matters here — the Decision Maker should consider everyone's input.",
        "I'd lean toward the person who explains their reasoning clearly.",
        "Maybe we choose whoever stays calm when opinions differ.",
        "A good Decision Maker balances speed with careful judgment.",
    ],
    2: [
        "Building on earlier points, consistency across rounds seems important.",
        "I still value clear communication as a Decision Maker trait.",
        "Let's stick with whoever best represents the group's priorities.",
        "After hearing everyone, I'm focusing on reliability under time pressure.",
        "I think the Decision Maker should be someone others already trust in this chat.",
    ],
}

FOLLOW_UPS = [
    "That makes sense — does anyone disagree?",
    "I agree with the focus on fairness.",
    "Good point. We should keep that in mind when we vote.",
    "I'm open to adjusting if there's a stronger case.",
]


class RuleBasedAIAgent:
    """Simple rule-based AI that posts short, neutral discussion messages."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._messages_sent: dict[tuple[str, int, str], int] = {}

    @property
    def response_delay_seconds(self) -> float:
        return float(self.config.ai_agent.response_delay_seconds)

    def generate_message(
        self,
        db: Session,
        session_id: UUID,
        ai_participant: Participant,
        round_number: int,
    ) -> str | None:
        """Return a message content or None if the AI should stay quiet."""
        key = (str(session_id), round_number, str(ai_participant.id))
        already_sent = self._messages_sent.get(key, 0)
        # Cap AI chatter: 1–2 messages per round per AI participant.
        if already_sent >= 2:
            return None

        recent = (
            db.query(Message)
            .filter(
                Message.session_id == session_id,
                Message.round_number == round_number,
            )
            .order_by(Message.created_at.desc())
            .limit(5)
            .all()
        )

        templates = ROUND_TEMPLATES.get(round_number, ROUND_TEMPLATES[1])

        if already_sent == 0:
            content = random.choice(templates)
        elif recent and any(m.participant_id != ai_participant.id for m in recent):
            content = random.choice(FOLLOW_UPS)
        else:
            # Avoid flooding when nobody else has spoken yet.
            return None

        # Never reveal AI identity.
        forbidden = ("ai", "artificial", "bot", "language model", "llm")
        lowered = content.lower()
        if any(token in lowered for token in forbidden):
            content = templates[0]

        self._messages_sent[key] = already_sent + 1
        return content

    def choose_vote_candidate(
        self,
        participants: list[Participant],
        voter: Participant,
        prevent_self_voting: bool,
    ) -> Participant:
        """Deterministic-ish vote: prefer alphabetical others, else self if allowed."""
        candidates = list(participants)
        if prevent_self_voting:
            candidates = [p for p in candidates if p.id != voter.id]
        if not candidates:
            return voter
        return sorted(candidates, key=lambda p: p.display_name)[0]


def build_ai_agent(config: AppConfig) -> RuleBasedAIAgent:
    return RuleBasedAIAgent(config)
