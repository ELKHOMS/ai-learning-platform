"""Spaced repetition with the SM-2 algorithm (SuperMemo 2, Wozniak 1990).

A question answered wrong becomes a review card due tomorrow. Each review is graded
0-5 (we map: wrong → 1, right after a recent lapse → 3, right → 4):

* grade < 3: repetitions reset, interval 1 day
* otherwise: interval 1 day, then 6 days, then previous interval × ease
* ease += 0.1 − (5 − grade) × (0.08 + (5 − grade) × 0.02), never below 1.3
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ReviewCard


def schedule(card: ReviewCard, grade: int, today: date) -> ReviewCard:
    if not 0 <= grade <= 5:
        raise ValueError("grade must be 0-5")
    if grade < 3:
        card.repetitions = 0
        card.interval_days = 1
        card.lapses += 1
    else:
        card.repetitions += 1
        if card.repetitions == 1:
            card.interval_days = 1
        elif card.repetitions == 2:
            card.interval_days = 6
        else:
            card.interval_days = max(1, round(card.interval_days * card.ease))
    card.ease = max(1.3, card.ease + 0.1 - (5 - grade) * (0.08 + (5 - grade) * 0.02))
    card.due = today + timedelta(days=card.interval_days)
    return card


def record_mistake(db: Session, user_id: int, question_id: str, today: date) -> ReviewCard:
    """Add the question to the review deck (or push an existing card back to tomorrow)."""
    card = db.scalar(select(ReviewCard).where(ReviewCard.user_id == user_id, ReviewCard.question_id == question_id))
    if card is None:
        card = ReviewCard(user_id=user_id, question_id=question_id, ease=2.5, interval_days=0, repetitions=0,
                          lapses=0, due=today)
        db.add(card)
    return schedule(card, 1, today)


def review(card: ReviewCard, correct: bool, today: date) -> ReviewCard:
    grade = 1 if not correct else (3 if card.lapses >= 2 and card.repetitions == 0 else 4)
    return schedule(card, grade, today)


def due_cards(db: Session, user_id: int, today: date) -> list[ReviewCard]:
    return list(db.scalars(select(ReviewCard).where(ReviewCard.user_id == user_id, ReviewCard.due <= today)
                           .order_by(ReviewCard.due, ReviewCard.id)))


def due_count(db: Session, user_id: int, today: date) -> int:
    return db.scalar(select(func.count()).select_from(ReviewCard)
                     .where(ReviewCard.user_id == user_id, ReviewCard.due <= today)) or 0


def due_by_day(db: Session, user_id: int, start: date, days: int) -> dict[date, int]:
    """Cards due on each of the next ``days`` days; overdue cards count on ``start``."""
    out = {start + timedelta(days=i): 0 for i in range(days)}
    for (due,) in db.execute(select(ReviewCard.due).where(ReviewCard.user_id == user_id,
                                                          ReviewCard.due < start + timedelta(days=days))):
        out[max(due, start)] += 1
    return out
