"""Rule-based recommendations: what to do next, and why."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from ..catalog import Catalog
from ..models import User
from . import certificates, progress, srs


@dataclass
class Recommendation:
    kind: str     # review | weak | next | assignment | certificate
    title: str
    reason: str
    url: str
    minutes: int


def recommendations(db: Session, cat: Catalog, user: User, today: date, limit: int = 5) -> list[Recommendation]:
    out: list[Recommendation] = []
    due = srs.due_count(db, user.id, today)
    if due:
        out.append(Recommendation("review", f"Review {due} question{'s' if due != 1 else ''}",
                                  "Reviewing just before you forget is what makes knowledge stick.", "/review",
                                  max(2, due)))
    for t in progress.weak_topics(db, cat, user.id)[:2]:
        lesson = cat.topic_lessons[t.topic][0]
        out.append(Recommendation("weak", f"Strengthen: {t.title}",
                                  f"You answered {t.correct} of {t.answered} right on this topic.",
                                  f"/quiz/start?subject={t.subject_id}&topic={t.topic}", 10))
        out.append(Recommendation("weak", f"Re-read: {lesson.title}", "The lesson behind your weakest topic.",
                                  f"/lessons/{lesson.id}", lesson.minutes))
    done = progress.completed(db, user.id)
    nxt = progress.path_progress(cat, user, done).next_lesson
    if nxt:
        out.append(Recommendation("next", f"Next lesson: {nxt.title}",
                                  f"Continues your {cat.paths[user.path_id].title} path." if user.path_id in cat.paths
                                  else "Next in your path.", f"/lessons/{nxt.id}", nxt.minutes))
    passed = progress.passed_assignments(db, user.id)
    for a in cat.assignments.values():
        if a.id not in passed and any(lesson.id in done for lesson in cat.topic_lessons.get(a.topic, [])):
            out.append(Recommendation("assignment", f"Assignment: {a.title}", "You've studied this topic; apply it.",
                                      f"/assignments/{a.id}", 15))
            break
    for sid in cat.subjects:
        state = certificates.status(db, cat, user.id, sid)
        if state == "ready":
            out.append(Recommendation("certificate", f"Take the {cat.subjects[sid].title} certificate exam",
                                      "You finished every lesson. Score 80% or more to earn it.",
                                      f"/quiz/start?subject={sid}&mode=exam", 12))
            break
    return out[:limit]
