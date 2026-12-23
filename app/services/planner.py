"""Weekly study planner: fits reviews, weak-topic practice and new lessons into a daily time budget."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..catalog import Catalog
from ..models import User
from . import progress, srs

REVIEW_MIN_PER_CARD = 1
PRACTICE_MIN = 10


@dataclass
class PlanItem:
    kind: str
    title: str
    minutes: int
    url: str


@dataclass
class PlanDay:
    day: date
    items: list[PlanItem] = field(default_factory=list)

    @property
    def minutes(self) -> int:
        return sum(i.minutes for i in self.items)


def week_plan(db: Session, cat: Catalog, user: User, today: date, days: int = 7) -> list[PlanDay]:
    budget = max(10, user.daily_minutes)
    due = srs.due_by_day(db, user.id, today, days)
    weak = progress.weak_topics(db, cat, user.id)
    done = progress.completed(db, user.id)
    queue = [lesson for lesson in cat.path_lessons(user.path_id) if lesson.id not in done]
    plan = []
    for i in range(days):
        d = PlanDay(today + timedelta(days=i))
        left = budget
        if due[d.day]:
            m = min(left, due[d.day] * REVIEW_MIN_PER_CARD)
            d.items.append(PlanItem("review", f"Review {due[d.day]} card{'s' if due[d.day] != 1 else ''}", m, "/review"))
            left -= m
        if weak and left >= PRACTICE_MIN and i % 2 == 0:  # practise weak topics every other day
            t = weak[(i // 2) % len(weak)]
            d.items.append(PlanItem("practice", f"Practice: {t.title}", PRACTICE_MIN,
                                    f"/quiz/start?subject={t.subject_id}&topic={t.topic}"))
            left -= PRACTICE_MIN
        while queue and queue[0].minutes <= left:
            lesson = queue.pop(0)
            d.items.append(PlanItem("lesson", lesson.title, lesson.minutes, f"/lessons/{lesson.id}"))
            left -= lesson.minutes
        if not d.items and queue:  # a lesson longer than the budget still gets a day of its own
            lesson = queue.pop(0)
            d.items.append(PlanItem("lesson", lesson.title, lesson.minutes, f"/lessons/{lesson.id}"))
        plan.append(d)
    return plan
