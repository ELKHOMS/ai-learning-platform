import re
from datetime import timedelta

from sqlalchemy import select

from app.config import today
from app.models import Answer, Certificate, LessonProgress, QuizAttempt, ReviewCard, User
from app.services import assistant, certificates, planner, progress, quiz

from .conftest import PW, register, token


def tok(client, url="/dashboard"):
    return token(client, url)


def test_pages_need_sign_in(client):
    for url in ("/dashboard", "/lessons/sql-joins", "/review", "/analytics", "/assistant"):
        r = client.get(url, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_register_validation(client):
    r = client.post("/register", data={"name": "", "email": "bad", "password": "short", "path_id": "x",
                                       "csrf_token": token(client, "/register")})
    assert r.status_code == 422
    for msg in ("Enter your name", "valid email", "at least 10", "Pick a learning path"):
        assert msg in r.text


def test_csrf_is_required(user_client):
    r = user_client.post("/lessons/sql-joins/complete", data={"csrf_token": "forged"})
    assert r.status_code == 400


def test_lockout_and_open_redirect(client, db):
    register(client)
    client.post("/logout", data={"csrf_token": tok(client)})
    for _ in range(5):
        client.post("/login", data={"email": "sara@example.com", "password": "wrong", "csrf_token": token(client)})
    r = client.post("/login", data={"email": "sara@example.com", "password": PW, "csrf_token": token(client)})
    assert r.status_code == 429
    register(client, email="omar@example.com", name="Omar")
    client.post("/logout", data={"csrf_token": tok(client)})
    r = client.post("/login", data={"email": "omar@example.com", "password": PW, "next": "//evil.example",
                                    "csrf_token": token(client)}, follow_redirects=False)
    assert r.headers["location"] == "/dashboard"
    assert db.scalar(select(User).where(User.email == "omar@example.com")).password_hash.startswith("scrypt$")


def test_lesson_complete_note_bookmark(user_client, db):
    t = tok(user_client, "/lessons/sql-joins")
    user_client.post("/lessons/sql-joins/complete", data={"csrf_token": t})
    user_client.post("/lessons/sql-joins/note", data={"body": "LEFT JOIN keeps all customers", "csrf_token": t})
    user_client.post("/lessons/sql-joins/bookmark", data={"csrf_token": t})
    assert db.scalar(select(LessonProgress.lesson_id)) == "sql-joins"
    page = user_client.get("/library").text
    assert "LEFT JOIN keeps all customers" in page and "Joining tables" in page
    user_client.post("/lessons/sql-joins/bookmark", data={"csrf_token": t})  # toggles off
    assert "Bookmarked" not in user_client.get("/lessons/sql-joins").text


def answer_all(client, attempt_id, pick_right, cat):
    """Answer every question of an attempt through the pages; returns number answered."""
    n = 0
    while True:
        page = client.get(f"/quiz/{attempt_id}").text
        if "question_id" not in page:
            return n
        qid = re.search(r'name="question_id" value="([^"]+)"', page).group(1)
        q = cat.questions[qid]
        order = quiz.choice_order(f"{attempt_id}-{qid}", len(q.choices))
        want = q.answer if pick_right else (q.answer + 1) % len(q.choices)
        r = client.post(f"/quiz/{attempt_id}/answer", data={"question_id": qid, "choice": order.index(want),
                                                            "csrf_token": token(client, f"/quiz/{attempt_id}")})
        assert ("Correct!" in r.text) == pick_right
        n += 1


def start(client, **form):
    r = client.post("/quiz/start", data={**form, "csrf_token": tok(client)}, follow_redirects=False)
    return int(r.headers["location"].rsplit("/", 1)[1]) if r.headers["location"].startswith("/quiz/") else None


def test_adaptive_quiz_flow_and_review(user_client, db, cat):
    aid = start(user_client, subject="sql")
    assert answer_all(user_client, aid, pick_right=False, cat=cat) == 8
    a = db.get(QuizAttempt, aid)
    assert a.finished_at and a.score == 0
    assert db.query(ReviewCard).count() == 8  # every mistake became a review card
    db.expire_all()
    assert "0%" in user_client.get(f"/quiz/{aid}").text
    tid = start(user_client, subject="sql", topic="sql-joins")
    answer_all(user_client, tid, pick_right=False, cat=cat)
    assert "sql-joins" in {t.topic for t in progress.weak_topics(db, cat, a.user_id)}
    # cards are due tomorrow, not today
    assert "Nothing to review" in user_client.get("/review").text
    for card in db.scalars(select(ReviewCard)):
        card.due = today()
    db.commit()
    page = user_client.get("/review").text
    card_id = int(re.search(r'action="/review/(\d+)"', page).group(1))
    card = db.get(ReviewCard, card_id)
    q = cat.questions[card.question_id]
    order = quiz.choice_order(f"review-{card.id}-{card.due}", len(q.choices))
    r = user_client.post(f"/review/{card_id}", data={"choice": order.index(q.answer), "csrf_token": tok(user_client)})
    assert "Correct!" in r.text
    db.expire_all()
    assert db.get(ReviewCard, card_id).due == today() + timedelta(days=1)
    assert db.query(Answer).filter_by(source="review").count() == 1


def test_quiz_rejects_stale_or_foreign_answers(user_client, client, db, cat):
    aid = start(user_client, subject="python")
    r = user_client.post(f"/quiz/{aid}/answer", data={"question_id": "py-q999", "choice": 0,
                                                      "csrf_token": tok(user_client)}, follow_redirects=True)
    assert "no longer current" in r.text
    user_client.post("/logout", data={"csrf_token": tok(user_client)})
    register(user_client, email="other@example.com", name="Other")
    assert user_client.get(f"/quiz/{aid}").status_code == 404


def test_topic_quiz_uses_only_that_topic(user_client, db, cat):
    aid = start(user_client, subject="statistics", topic="st-inference")
    answer_all(user_client, aid, True, cat)
    assert {a.topic for a in db.scalars(select(Answer))} == {"st-inference"}


def test_exam_and_certificate(user_client, db, cat):
    assert start(user_client, subject="statistics", mode="exam") is None  # locked until lessons are done
    uid = db.scalar(select(User.id))
    for lesson in cat.subjects["statistics"].lessons:
        db.add(LessonProgress(user_id=uid, lesson_id=lesson.id))
    db.commit()
    aid = start(user_client, subject="statistics", mode="exam")
    assert answer_all(user_client, aid, True, cat) == certificates.EXAM_LENGTH
    topics = [a.topic for a in db.scalars(select(Answer))]
    assert set(topics) == set(cat.subjects["statistics"].topics)  # the exam covers every topic
    cert = db.scalar(select(Certificate))
    assert cert.score == 1.0
    pdf = user_client.get(f"/certificates/{cert.code}.pdf")
    assert pdf.content.startswith(b"%PDF")
    user_client.post("/logout", data={"csrf_token": tok(user_client)})
    assert "Valid certificate" in user_client.get(f"/verify/{cert.code}").text  # public
    assert user_client.get("/verify/nope").status_code == 404
    assert user_client.get(f"/certificates/{cert.code}.pdf", follow_redirects=False).status_code == 303


def test_failed_exam_gives_no_certificate(user_client, db, cat):
    uid = db.scalar(select(User.id))
    for lesson in cat.subjects["python"].lessons:
        db.add(LessonProgress(user_id=uid, lesson_id=lesson.id))
    db.commit()
    aid = start(user_client, subject="python", mode="exam")
    answer_all(user_client, aid, False, cat)
    assert db.scalar(select(Certificate)) is None
    assert "You need 80%" in user_client.get(f"/quiz/{aid}").text


def test_sql_assignment_through_page(user_client, db, cat):
    a = cat.assignments["sql-a1"]
    r = user_client.post("/assignments/sql-a1", data={"query": a.solution, "csrf_token": tok(user_client)})
    assert "Correct!" in r.text and "revenue" in r.text
    r = user_client.post("/assignments/sql-a1", data={"query": "delete from products",
                                                     "csrf_token": tok(user_client)})
    assert "Only SELECT" in r.text
    assert "Passed" in user_client.get("/assignments").text


def test_planner_fits_budget_and_puts_reviews_first(user_client, db, cat):
    user = db.scalar(select(User))
    plan = planner.week_plan(db, cat, user, today())
    assert len(plan) == 7 and plan[0].items[0].kind == "lesson"
    assert all(d.minutes <= max(user.daily_minutes, max((i.minutes for i in d.items), default=0)) for d in plan)
    db.add(ReviewCard(user_id=user.id, question_id="sql-q1", ease=2.5, interval_days=1, repetitions=0, lapses=1,
                      due=today()))
    db.commit()
    assert planner.week_plan(db, cat, user, today())[0].items[0].kind == "review"


def test_recommendations_and_dashboard(user_client, db, cat):
    page = user_client.get("/dashboard").text
    assert "Next lesson: Centre and spread" in page  # data-analyst path starts with statistics


def test_assistant_local(user_client, db, cat):
    user = db.scalar(select(User))
    r = assistant.answer("What is the difference between WHERE and HAVING?", db, cat, user, today())
    assert r.engine == "local" and any(lesson.id == "sql-aggregate" for lesson in r.sources)
    assert "couldn't find" in assistant.answer("best pizza in Naples", db, cat, user, today()).text
    assert "Next lesson" in assistant.answer("what should I study next?", db, cat, user, today()).text
    page = user_client.post("/assistant", data={"q": "How do I avoid overfitting?", "csrf_token": tok(user_client)}).text
    assert "Overfitting" in page or "overfitting" in page


def test_assistant_uses_claude_when_enabled(monkeypatch, db, cat):
    user = User(email="a@b.co", name="A", password_hash="x")
    db.add(user)
    db.commit()

    class Block:
        type = "text"
        text = "Use **HAVING** for aggregate conditions (from *GROUP BY and aggregates*)."

    class Resp:
        stop_reason = "end_turn"
        content = [Block()]

    calls = {}

    class Messages:
        def create(self, **kw):
            calls.update(kw)
            return Resp()

    class Client:
        class beta:
            messages = Messages()

    from app import config
    monkeypatch.setattr(assistant, "settings", config.Settings(ai_tutor=True))
    monkeypatch.setattr(assistant, "_client", lambda: Client())
    r = assistant.answer("WHERE vs HAVING?", db, cat, user, today())
    assert r.engine == "claude" and "HAVING" in r.text
    assert calls["model"] == "claude-opus-5-6" and calls["fallbacks"] == "default"
    assert "GROUP BY" in calls["system"]  # grounded in retrieved lesson text
    Resp.stop_reason = "refusal"
    assert assistant.answer("WHERE vs HAVING?", db, cat, user, today()).engine == "local"


def test_settings_and_search(user_client, db):
    t = tok(user_client, "/settings")
    user_client.post("/settings", data={"name": "Sara A", "path_id": "ml-engineer", "daily_minutes": 60, "csrf_token": t})
    user = db.scalar(select(User))
    db.refresh(user)
    assert (user.path_id, user.daily_minutes) == ("ml-engineer", 60)
    r = user_client.post("/settings", data={"name": "Sara", "path_id": "ml-engineer", "daily_minutes": 5,
                                            "csrf_token": t}, follow_redirects=True)
    assert "10 to 240" in r.text
    assert "CTEs and window functions" in user_client.get("/search?q=window functions").text


def test_streak_counts_consecutive_days():
    from collections import Counter
    d = today()
    days = Counter({d: 2, d - timedelta(days=1): 1, d - timedelta(days=2): 3, d - timedelta(days=4): 1})
    assert progress.streak(days, d) == 3
    assert progress.streak(Counter({d - timedelta(days=1): 1}), d) == 1  # yesterday still counts
    assert progress.streak(Counter(), d) == 0


def test_health(client):
    assert client.get("/api/health").json()["lessons"] == 28


def test_security_headers(client):
    r = client.get("/login")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
