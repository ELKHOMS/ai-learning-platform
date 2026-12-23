"""Create a demo learner with synthetic history, so every page has something to show.

    python -m app.seed_demo            # demo@learnpath.example / demo-pass-2025
    python -m app.seed_demo --reset    # delete and recreate the demo learner

All activity is simulated by a seeded random generator. It is not real learner data.
"""
from __future__ import annotations

import argparse
import random
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import delete, select

from . import security
from .catalog import catalog
from .config import today
from .db import Base, SessionLocal, engine
from .models import (
    Answer,
    Bookmark,
    Certificate,
    LessonProgress,
    Note,
    QuizAttempt,
    ReviewCard,
    Submission,
    TopicSkill,
    User,
)
from .services import adaptive, certificates, srs

EMAIL = "demo@learnpath.example"
PASSWORD = "demo-pass-2025"


def build(reset: bool = False, seed: int = 11) -> User:
    Base.metadata.create_all(engine)
    cat, rng, day0 = catalog(), random.Random(seed), today()
    with SessionLocal() as db:
        old = db.scalar(select(User).where(User.email == EMAIL))
        if old and not reset:
            print("Demo learner exists; use --reset to recreate it.")
            return old
        if old:
            for model in (Answer, QuizAttempt, ReviewCard, LessonProgress, Note, Bookmark, TopicSkill, Submission,
                          Certificate):
                db.execute(delete(model).where(model.user_id == old.id))
            db.delete(old)
            db.commit()
        user = User(email=EMAIL, name="Demo Learner", password_hash=security.hash_password(PASSWORD),
                    path_id="data-analyst", daily_minutes=40)
        db.add(user)
        db.commit()
        skill = {"st": 0.9, "py": 0.6, "sql": -0.4, "da": 0.1}  # simulated true ability per subject prefix
        lessons = cat.path_lessons(user.path_id)[:13]  # about two and a half subjects done
        for i, lesson in enumerate(lessons):
            when = datetime.combine(day0 - timedelta(days=26 - 2 * i), time(19, rng.randint(0, 59)), timezone.utc)
            db.add(LessonProgress(user_id=user.id, lesson_id=lesson.id, completed_at=when))
        db.commit()
        studied = {lesson.subject_id for lesson in lessons}
        for d in range(24, -1, -1):
            if rng.random() < 0.25 and d > 2:  # some rest days; the last three days are active (a streak)
                continue
            sid = rng.choice(sorted(studied))
            subject = cat.subjects[sid]
            attempt = QuizAttempt(user_id=user.id, subject_id=sid, mode="adaptive", length=6,
                                  started_at=datetime.combine(day0 - timedelta(days=d), time(20), timezone.utc))
            db.add(attempt)
            db.flush()
            for k, q in enumerate(rng.sample(list(subject.questions), 6)):
                theta = skill.get(q.id.split("-")[0], 0.0)
                correct = rng.random() < adaptive.p_correct(theta, q.difficulty)
                at = attempt.started_at + timedelta(minutes=k)
                db.add(Answer(attempt_id=attempt.id, user_id=user.id, question_id=q.id, topic=q.topic,
                              chosen=q.answer if correct else (q.answer + 1) % len(q.choices), correct=correct,
                              answered_at=at))
                adaptive.update(db, user.id, q, correct)
                if not correct:
                    srs.record_mistake(db, user.id, q.id, at.date())
            attempt.finished_at = attempt.started_at + timedelta(minutes=7)
            db.commit()
        db.add(Note(user_id=user.id, lesson_id="sql-aggregate",
                    body="WHERE filters rows, HAVING filters groups.\nOrder: FROM, WHERE, GROUP BY, HAVING, SELECT, ORDER BY."))
        db.add(Bookmark(user_id=user.id, lesson_id="sql-joins"))
        db.add(Bookmark(user_id=user.id, lesson_id="st-sampling"))
        if certificates.status(db, cat, user.id, "statistics") == "ready":
            certificates.issue(db, user.id, "statistics", 0.9)
        db.commit()
        return user


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()
    build(reset=args.reset)
    print(f"Demo learner ready: {EMAIL} / {PASSWORD}")
