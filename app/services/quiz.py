"""Quiz sessions: adaptive practice, single-topic practice, and certificate exams."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from ..catalog import Catalog, Question
from ..models import Answer, QuizAttempt, ReviewCard, now
from . import adaptive, certificates, srs

LENGTHS = {"adaptive": 8, "topic": 5, "exam": certificates.EXAM_LENGTH}


class QuizError(Exception):
    pass


def choice_order(seed: str, n: int) -> list[int]:
    """Stable shuffled order of answer choices, so the right answer isn't always in the same place."""
    order = list(range(n))
    random.Random(seed).shuffle(order)
    return order


def pool(cat: Catalog, attempt: QuizAttempt) -> list[Question]:
    qs = list(cat.subjects[attempt.subject_id].questions)
    return [q for q in qs if q.topic == attempt.topic] if attempt.topic else qs


def start(db: Session, cat: Catalog, user_id: int, subject_id: str, mode: str, topic: str | None) -> QuizAttempt:
    if subject_id not in cat.subjects:
        raise QuizError("Unknown subject.")
    if mode not in LENGTHS:
        raise QuizError("Unknown quiz mode.")
    if mode == "exam":
        topic = None
        if certificates.status(db, cat, user_id, subject_id) == "locked":
            raise QuizError("Finish every lesson of this subject before taking its exam.")
    if topic and topic not in cat.subjects[subject_id].topics:
        raise QuizError("Unknown topic.")
    mode = "topic" if topic else mode
    attempt = QuizAttempt(user_id=user_id, subject_id=subject_id, mode=mode, topic=topic)
    db.add(attempt)
    db.flush()
    attempt.length = min(LENGTHS[mode], len(pool(cat, attempt)))
    attempt.current_question = _next(db, cat, attempt, asked=set()).id
    db.commit()
    return attempt


def _next(db: Session, cat: Catalog, attempt: QuizAttempt, asked: set[str]) -> Question | None:
    rng = random.Random(f"{attempt.id}-{len(asked)}")
    questions = pool(cat, attempt)
    if attempt.mode == "exam":  # cover topics evenly, no adaptation, so the score is comparable
        remaining = [q for q in questions if q.id not in asked]
        if not remaining:
            return None
        per_topic = {t: sum(cat.questions[a].topic == t for a in asked) for t in {q.topic for q in remaining}}
        least = min(per_topic.values())
        return rng.choice([q for q in remaining if per_topic[q.topic] == least])
    ratings = {t: s.rating for t, s in adaptive.skills(db, attempt.user_id).items()}
    return adaptive.pick_next(questions, ratings, asked, rng)


@dataclass
class Feedback:
    question: Question
    chosen: int        # original index
    correct: bool
    finished: bool
    certificate_code: str | None = None


def submit(db: Session, cat: Catalog, attempt: QuizAttempt, question_id: str, shown_index: int, today: date) -> Feedback:
    if attempt.finished_at is not None:
        raise QuizError("This quiz is already finished.")
    if question_id != attempt.current_question:
        raise QuizError("That question is no longer current; reload the quiz.")
    q = cat.questions[question_id]
    order = choice_order(f"{attempt.id}-{q.id}", len(q.choices))
    if not 0 <= shown_index < len(order):
        raise QuizError("Pick one of the answers.")
    chosen = order[shown_index]
    correct = chosen == q.answer
    db.add(Answer(attempt_id=attempt.id, user_id=attempt.user_id, question_id=q.id, topic=q.topic, chosen=chosen,
                  correct=correct, source="quiz"))
    adaptive.update(db, attempt.user_id, q, correct)
    if not correct:
        srs.record_mistake(db, attempt.user_id, q.id, today)
    db.flush()
    asked = {a.question_id for a in attempt.answers} | {q.id}
    nxt = _next(db, cat, attempt, asked) if len(asked) < attempt.length else None
    attempt.current_question = nxt.id if nxt else None
    code = None
    if nxt is None:
        attempt.finished_at = now()
        db.flush()
        if attempt.mode == "exam":
            score = sum(a.correct for a in attempt.answers) / len(attempt.answers)
            cert = certificates.issue(db, attempt.user_id, attempt.subject_id, score)
            code = cert.code if cert else None
    db.commit()
    return Feedback(q, chosen, correct, nxt is None, code)


def review_answer(db: Session, cat: Catalog, card: ReviewCard, shown_index: int, today: date) -> Feedback:
    q = cat.questions[card.question_id]
    order = choice_order(f"review-{card.id}-{card.due}", len(q.choices))
    if not 0 <= shown_index < len(order):
        raise QuizError("Pick one of the answers.")
    chosen = order[shown_index]
    correct = chosen == q.answer
    db.add(Answer(attempt_id=None, user_id=card.user_id, question_id=q.id, topic=q.topic, chosen=chosen,
                  correct=correct, source="review"))
    adaptive.update(db, card.user_id, q, correct)
    srs.review(card, correct, today)
    db.commit()
    return Feedback(q, chosen, correct, finished=False)
