"""Adaptive question selection with a one-parameter logistic (Rasch / Elo-style) model.

* Each learner has an ability per topic, ``theta`` (0 = average).
* Each question has a difficulty ``b``: easy −1, medium 0, hard +1.
* P(correct) = 1 / (1 + exp(−(theta − b))).
* After each answer: theta += k · (outcome − P), with k shrinking as evidence grows.
* The next question is the unanswered one whose predicted success is closest to 70%: hard enough to
  stretch the learner, easy enough to keep them going.
"""
from __future__ import annotations

import math
import random

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..catalog import Question
from ..models import TopicSkill

DIFFICULTY = {1: -1.0, 2: 0.0, 3: 1.0}
TARGET = 0.7


def p_correct(theta: float, difficulty: int) -> float:
    return 1 / (1 + math.exp(-(theta - DIFFICULTY[difficulty])))


def step_size(answered: int) -> float:
    return max(0.25, 1.0 / math.sqrt(answered + 1))


def skills(db: Session, user_id: int) -> dict[str, TopicSkill]:
    return {s.topic: s for s in db.scalars(select(TopicSkill).where(TopicSkill.user_id == user_id))}


def update(db: Session, user_id: int, question: Question, correct: bool) -> TopicSkill:
    skill = db.scalar(select(TopicSkill).where(TopicSkill.user_id == user_id, TopicSkill.topic == question.topic))
    if skill is None:
        skill = TopicSkill(user_id=user_id, topic=question.topic, rating=0.0, answered=0, correct=0)
        db.add(skill)
    expected = p_correct(skill.rating, question.difficulty)
    skill.rating = max(-4.0, min(4.0, skill.rating + step_size(skill.answered) * ((1 if correct else 0) - expected)))
    skill.answered += 1
    skill.correct += int(correct)
    return skill


def pick_next(pool: list[Question], ratings: dict[str, float], exclude: set[str], rng: random.Random) -> Question | None:
    """Choose the question whose predicted success is closest to TARGET; ties broken at random."""
    candidates = [q for q in pool if q.id not in exclude]
    if not candidates:
        return None
    rng.shuffle(candidates)
    return min(candidates, key=lambda q: abs(p_correct(ratings.get(q.topic, 0.0), q.difficulty) - TARGET))


def mastery(skill: TopicSkill | None) -> float:
    """Probability of answering a medium question correctly, 0..1."""
    return p_correct(skill.rating if skill else 0.0, 2)
