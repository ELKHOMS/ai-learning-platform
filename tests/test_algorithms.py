import random
from datetime import date, timedelta

import pytest

from app.models import ReviewCard, TopicSkill, User
from app.services import adaptive, sqlcheck, srs


def test_logistic_probabilities():
    assert adaptive.p_correct(0, 2) == pytest.approx(0.5)
    assert adaptive.p_correct(0, 1) > 0.7 > adaptive.p_correct(0, 3)


def test_selection_targets_seventy_percent(cat):
    pool = list(cat.subjects["sql"].questions)
    rng = random.Random(1)
    # a beginner gets easy questions, a strong learner hard ones
    assert adaptive.pick_next(pool, {}, set(), rng).difficulty == 1
    strong = {t: 2.0 for t in cat.subjects["sql"].topics}
    assert adaptive.pick_next(pool, strong, set(), rng).difficulty == 3
    assert adaptive.pick_next(pool, {}, {q.id for q in pool}, rng) is None


def test_skill_updates_and_converges(db, cat):
    user = User(email="t@example.com", name="T", password_hash="x")
    db.add(user)
    db.commit()
    q = cat.questions["sql-q3"]  # difficulty 2
    for _ in range(12):
        adaptive.update(db, user.id, q, True)
    s = db.query(TopicSkill).one()
    assert s.answered == 12 and s.correct == 12 and s.rating > 1.5
    before = s.rating
    adaptive.update(db, user.id, q, False)
    assert s.rating < before


def test_sm2_schedule():
    today = date(2026, 1, 1)
    card = ReviewCard(ease=2.5, interval_days=0, repetitions=0, lapses=0, due=today)
    srs.schedule(card, 1, today)
    assert (card.interval_days, card.repetitions, card.due) == (1, 0, today + timedelta(days=1))
    srs.schedule(card, 4, today)
    assert card.interval_days == 1
    srs.schedule(card, 4, today)
    assert card.interval_days == 6
    srs.schedule(card, 4, today)
    assert card.interval_days == round(6 * card.ease)
    ease = card.ease
    srs.schedule(card, 5, today)
    assert card.ease > ease
    for _ in range(20):
        srs.schedule(card, 0, today)
    assert card.ease == pytest.approx(1.3)


def test_sql_grader_accepts_equivalent_and_rejects_wrong(cat):
    a = cat.assignments["sql-a2"]
    ok = sqlcheck.grade("select name from customers where customer_id not in (select customer_id from orders) "
                        "order by name", a.solution, a.ordered)
    assert ok.passed, ok.feedback
    wrong_order = sqlcheck.grade("select name from customers where customer_id not in "
                                 "(select customer_id from orders) order by name desc", a.solution, a.ordered)
    assert not wrong_order.passed and "order" in wrong_order.feedback.lower()
    assert not sqlcheck.grade("select name from customers", a.solution, a.ordered).passed
    b = cat.assignments["sql-a3"]
    assert sqlcheck.grade(b.solution, b.solution, b.ordered).passed


@pytest.mark.parametrize("query", [
    "delete from customers", "drop table orders", "select 1; delete from customers", "attach database 'x' as y",
    "pragma table_info(customers)", "insert into customers values (99, 'x', 'y')",
    "with recursive r(n) as (select 1 union all select n + 1 from r) select count(*) from r",
])
def test_sql_grader_is_read_only_and_bounded(query):
    with pytest.raises(sqlcheck.QueryError):
        sqlcheck.run(query)


def test_sql_grader_reports_errors():
    with pytest.raises(sqlcheck.QueryError, match="no such table"):
        sqlcheck.run("select * from nope")
