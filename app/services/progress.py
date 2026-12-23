"""Progress, streaks, weak topics and learning analytics for one learner."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..catalog import Catalog, Lesson
from ..config import local_date
from ..models import Answer, LessonProgress, QuizAttempt, Submission, User
from . import adaptive

WEAK_MASTERY = 0.4
WEAK_ACCURACY = 0.6
MIN_EVIDENCE = 3


def completed(db: Session, user_id: int) -> set[str]:
    return set(db.scalars(select(LessonProgress.lesson_id).where(LessonProgress.user_id == user_id)))


@dataclass
class PathProgress:
    done: int
    total: int
    next_lesson: Lesson | None

    @property
    def pct(self) -> float:
        return self.done / self.total if self.total else 0.0


def path_progress(cat: Catalog, user: User, done: set[str]) -> PathProgress:
    lessons = cat.path_lessons(user.path_id)
    nxt = next((lesson for lesson in lessons if lesson.id not in done), None)
    return PathProgress(sum(lesson.id in done for lesson in lessons), len(lessons), nxt)


def subject_progress(cat: Catalog, done: set[str]) -> dict[str, float]:
    return {sid: sum(lesson.id in done for lesson in s.lessons) / len(s.lessons) for sid, s in cat.subjects.items()}


@dataclass
class TopicStat:
    topic: str
    title: str
    subject_id: str
    answered: int
    correct: int
    mastery: float

    @property
    def accuracy(self) -> float | None:
        return self.correct / self.answered if self.answered else None

    @property
    def weak(self) -> bool:
        return self.answered >= MIN_EVIDENCE and ((self.accuracy or 0) < WEAK_ACCURACY or self.mastery < WEAK_MASTERY)


def topic_stats(db: Session, cat: Catalog, user_id: int) -> list[TopicStat]:
    sk = adaptive.skills(db, user_id)
    out = []
    for topic, lessons in cat.topic_lessons.items():
        s = sk.get(topic)
        out.append(TopicStat(topic, lessons[0].title, cat.topic_subject[topic], s.answered if s else 0,
                             s.correct if s else 0, adaptive.mastery(s)))
    return out


def weak_topics(db: Session, cat: Catalog, user_id: int) -> list[TopicStat]:
    """Topics with enough answers and low mastery or accuracy, weakest first."""
    return sorted((t for t in topic_stats(db, cat, user_id) if t.weak), key=lambda t: t.mastery)


def activity_days(db: Session, user_id: int) -> Counter:
    """Number of learning actions (answers + completed lessons) per local calendar day."""
    days: Counter = Counter()
    for (at,) in db.execute(select(Answer.answered_at).where(Answer.user_id == user_id)):
        days[local_date(at)] += 1
    for (at,) in db.execute(select(LessonProgress.completed_at).where(LessonProgress.user_id == user_id)):
        days[local_date(at)] += 1
    return days


def streak(days: Counter, today: date) -> int:
    """Consecutive active days ending today (or yesterday, so the streak survives until tonight)."""
    day = today if days.get(today) else today - timedelta(days=1)
    n = 0
    while days.get(day):
        n += 1
        day -= timedelta(days=1)
    return n


def study_minutes(cat: Catalog, db: Session, user_id: int) -> int:
    """Estimate: the stated length of each completed lesson plus one minute per answered question."""
    lessons = sum(cat.lessons[lid].minutes for lid in completed(db, user_id) if lid in cat.lessons)
    answers = len(list(db.scalars(select(Answer.id).where(Answer.user_id == user_id))))
    return lessons + answers


def subject_accuracy(db: Session, cat: Catalog, user_id: int) -> dict[str, tuple[int, int]]:
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for topic, correct in db.execute(select(Answer.topic, Answer.correct).where(Answer.user_id == user_id)):
        sid = cat.topic_subject.get(topic)
        if sid:
            totals[sid][0] += 1
            totals[sid][1] += int(correct)
    return {k: (v[0], v[1]) for k, v in totals.items()}


def recent_attempts(db: Session, user_id: int, limit: int = 10) -> list[QuizAttempt]:
    return list(db.scalars(select(QuizAttempt).where(QuizAttempt.user_id == user_id,
                                                     QuizAttempt.finished_at.is_not(None))
                           .order_by(QuizAttempt.finished_at.desc()).limit(limit)))


def passed_assignments(db: Session, user_id: int) -> set[str]:
    return set(db.scalars(select(Submission.assignment_id).where(Submission.user_id == user_id,
                                                                 Submission.passed.is_(True))))
