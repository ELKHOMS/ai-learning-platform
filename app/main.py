"""LearnPath: an adaptive learning platform (FastAPI, server-rendered pages)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from . import security
from .catalog import catalog
from .config import settings, today
from .db import Base, engine, get_db
from .models import Bookmark, Certificate, LessonProgress, Note, QuizAttempt, ReviewCard, Submission, User
from .services import assistant, certificates, planner, progress, quiz, recommend, sqlcheck, srs

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    catalog()  # fail fast on broken content
    yield


app = FastAPI(title="LearnPath", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=settings.key(), same_site="lax", https_only=settings.https_only_cookies,
                   max_age=60 * 60 * 24 * 14)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


class LoginRequired(Exception):
    pass


@app.exception_handler(LoginRequired)
async def _login_required(request: Request, exc: LoginRequired):
    return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)


@app.exception_handler(RequestValidationError)
async def _bad_input(request: Request, exc: RequestValidationError):
    return templates.TemplateResponse(request, "error.html", {"title": "Something was missing", "user": None,
                                                              "message": "Part of the form was missing or invalid. Go back and try again."},
                                      status_code=422)


@app.exception_handler(404)
async def _not_found(request: Request, exc):
    return templates.TemplateResponse(request, "error.html", {"title": "Not found", "user": None,
                                                              "message": "That page doesn't exist."}, status_code=404)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    if user is None:
        request.session.pop("uid", None)
        raise LoginRequired()
    return user


async def csrf(request: Request) -> None:
    form = await request.form()
    if not security.csrf_ok(request.session, form.get("csrf_token")):
        raise HTTPException(400, "The form expired. Go back, reload the page and try again.")


def render(request: Request, name: str, ctx: dict, status_code: int = 200) -> HTMLResponse:
    ctx.setdefault("user", None)
    ctx["csrf_token"] = security.csrf_token(request.session)
    ctx["cat"] = catalog()
    ctx["flash"] = request.session.pop("flash", None)
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def flash(request: Request, message: str, kind: str = "success") -> None:
    request.session["flash"] = {"message": message, "kind": kind}


def safe_next(target: str | None) -> str:
    return target if target and target.startswith("/") and not target.startswith("//") else "/dashboard"


# ------------------------------------------------------------------ accounts
@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    if request.session.get("uid"):
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "landing.html", {"title": "Learn data skills that stick"})


@app.get("/register", response_class=HTMLResponse)
def register_form(request: Request):
    return render(request, "register.html", {"title": "Create your account", "errors": [], "form": {}})


@app.post("/register", dependencies=[Depends(csrf)])
def register(request: Request, name: str = Form(""), email: str = Form(""), password: str = Form(""),
             path_id: str = Form("data-analyst"), db: Session = Depends(get_db)):
    email = email.strip().lower()
    errors = []
    if not name.strip():
        errors.append("Enter your name.")
    if "@" not in email or "." not in email.split("@")[-1]:
        errors.append("Enter a valid email address.")
    elif db.scalar(select(User.id).where(User.email == email)):
        errors.append("An account with this email exists. Sign in instead.")
    errors += security.password_problems(password, email)
    if path_id not in catalog().paths:
        errors.append("Pick a learning path.")
    if errors:
        return render(request, "register.html", {"title": "Create your account", "errors": errors,
                                                 "form": {"name": name, "email": email, "path_id": path_id}},
                      status_code=422)
    user = User(name=name.strip()[:120], email=email, password_hash=security.hash_password(password), path_id=path_id)
    db.add(user)
    db.commit()
    request.session.clear()
    request.session["uid"] = user.id
    flash(request, f"Welcome, {user.name}! Your first lesson is ready.")
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/dashboard"):
    return render(request, "login.html", {"title": "Sign in", "error": None, "next": safe_next(next), "email": ""})


@app.post("/login", dependencies=[Depends(csrf)])
def login(request: Request, email: str = Form(""), password: str = Form(""), next: str = Form("/dashboard"),
          db: Session = Depends(get_db)):
    email = email.strip().lower()
    ctx = {"title": "Sign in", "next": safe_next(next), "email": email}
    if security.locked(db, email):
        return render(request, "login.html", {**ctx, "error": "Too many failed attempts. Try again in 15 minutes."},
                      status_code=429)
    user = db.scalar(select(User).where(User.email == email))
    if not user or not security.verify_password(password, user.password_hash):
        security.record_failure(db, email)
        return render(request, "login.html", {**ctx, "error": "Wrong email or password."}, status_code=401)
    security.clear_failures(db, email)
    request.session.clear()  # new session on sign-in
    request.session["uid"] = user.id
    return RedirectResponse(safe_next(next), status_code=303)


@app.post("/logout", dependencies=[Depends(csrf)])
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, user: User = Depends(current_user)):
    return render(request, "settings.html", {"title": "Settings", "user": user})


@app.post("/settings", dependencies=[Depends(csrf)])
def save_settings(request: Request, name: str = Form(""), path_id: str = Form(""), daily_minutes: int = Form(0),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    if path_id not in catalog().paths or not 10 <= daily_minutes <= 240 or not name.strip():
        flash(request, "Check the values: daily time must be 10 to 240 minutes.", "danger")
        return RedirectResponse("/settings", status_code=303)
    user.name, user.path_id, user.daily_minutes = name.strip()[:120], path_id, daily_minutes
    db.commit()
    flash(request, "Settings saved.")
    return RedirectResponse("/settings", status_code=303)


# ------------------------------------------------------------------ learning
@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat, day = catalog(), today()
    done = progress.completed(db, user.id)
    days = progress.activity_days(db, user.id)
    return render(request, "dashboard.html", {
        "title": "Dashboard", "user": user, "path": cat.paths.get(user.path_id),
        "pp": progress.path_progress(cat, user, done), "subject_pct": progress.subject_progress(cat, done),
        "recs": recommend.recommendations(db, cat, user, day), "due": srs.due_count(db, user.id, day),
        "streak": progress.streak(days, day), "weak": progress.weak_topics(db, cat, user.id)[:3],
        "minutes": progress.study_minutes(cat, db, user.id), "today_plan": planner.week_plan(db, cat, user, day, 1)[0]})


@app.get("/paths", response_class=HTMLResponse)
def paths(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, "paths.html", {"title": "Learning paths", "user": user,
                                          "subject_pct": progress.subject_progress(catalog(), progress.completed(db, user.id))})


@app.post("/paths/{path_id}", dependencies=[Depends(csrf)])
def choose_path(request: Request, path_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if path_id not in catalog().paths:
        raise HTTPException(404)
    user.path_id = path_id
    db.commit()
    flash(request, f"Your path is now {catalog().paths[path_id].title}.")
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/subjects/{subject_id}", response_class=HTMLResponse)
def subject(request: Request, subject_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat = catalog()
    s = cat.subjects.get(subject_id)
    if s is None:
        raise HTTPException(404)
    stats = {t.topic: t for t in progress.topic_stats(db, cat, user.id)}
    return render(request, "subject.html", {"title": s.title, "user": user, "s": s, "done": progress.completed(db, user.id),
                                            "stats": stats, "cert": certificates.status(db, cat, user.id, s.id),
                                            "passed": progress.passed_assignments(db, user.id)})


@app.get("/lessons/{lesson_id}", response_class=HTMLResponse)
def lesson(request: Request, lesson_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat = catalog()
    lesson = cat.lessons.get(lesson_id)
    if not lesson:
        raise HTTPException(404)
    s = cat.subjects[lesson.subject_id]
    idx = lesson.order
    note = db.scalar(select(Note).where(Note.user_id == user.id, Note.lesson_id == lesson_id))
    marked = db.scalar(select(Bookmark.id).where(Bookmark.user_id == user.id, Bookmark.lesson_id == lesson_id))
    return render(request, "lesson.html", {
        "title": lesson.title, "user": user, "lesson": lesson, "s": s, "done": lesson_id in progress.completed(db, user.id),
        "prev": s.lessons[idx - 1] if idx > 0 else None, "next": s.lessons[idx + 1] if idx + 1 < len(s.lessons) else None,
        "note": note, "bookmarked": bool(marked)})


@app.post("/lessons/{lesson_id}/complete", dependencies=[Depends(csrf)])
def complete_lesson(request: Request, lesson_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat = catalog()
    if lesson_id not in cat.lessons:
        raise HTTPException(404)
    if lesson_id not in progress.completed(db, user.id):
        db.add(LessonProgress(user_id=user.id, lesson_id=lesson_id))
        db.commit()
    lesson = cat.lessons[lesson_id]
    flash(request, f"Nice work! Try a quick quiz on {lesson.title.lower()} to lock it in.")
    return RedirectResponse(f"/lessons/{lesson_id}", status_code=303)


@app.post("/lessons/{lesson_id}/bookmark", dependencies=[Depends(csrf)])
def toggle_bookmark(lesson_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if lesson_id not in catalog().lessons:
        raise HTTPException(404)
    b = db.scalar(select(Bookmark).where(Bookmark.user_id == user.id, Bookmark.lesson_id == lesson_id))
    if b:
        db.delete(b)
    else:
        db.add(Bookmark(user_id=user.id, lesson_id=lesson_id))
    db.commit()
    return RedirectResponse(f"/lessons/{lesson_id}", status_code=303)


@app.post("/lessons/{lesson_id}/note", dependencies=[Depends(csrf)])
def save_note(request: Request, lesson_id: str, body: str = Form(""), user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    if lesson_id not in catalog().lessons:
        raise HTTPException(404)
    note = db.scalar(select(Note).where(Note.user_id == user.id, Note.lesson_id == lesson_id))
    body = body.strip()[:5000]
    if not body and note:
        db.delete(note)
    elif body:
        if note:
            note.body = body
        else:
            db.add(Note(user_id=user.id, lesson_id=lesson_id, body=body))
    db.commit()
    flash(request, "Note saved." if body else "Note removed.")
    return RedirectResponse(f"/lessons/{lesson_id}#notes", status_code=303)


@app.get("/library", response_class=HTMLResponse)
def library(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    notes = list(db.scalars(select(Note).where(Note.user_id == user.id).order_by(Note.updated_at.desc())))
    marks = list(db.scalars(select(Bookmark).where(Bookmark.user_id == user.id).order_by(Bookmark.created_at.desc())))
    return render(request, "library.html", {"title": "Notes and bookmarks", "user": user, "notes": notes, "marks": marks})


@app.get("/search", response_class=HTMLResponse)
def search(request: Request, q: str = "", user: User = Depends(current_user)):
    cat = catalog()
    results = []
    if q.strip():
        seen = set()
        for p in assistant.search(cat, q, k=12):
            if p.lesson.id not in seen and p.score >= assistant.MIN_SCORE:
                seen.add(p.lesson.id)
                results.append(p)
        needle = q.strip().lower()
        for lesson in cat.lessons.values():
            if needle in lesson.title.lower() and lesson.id not in seen:
                results.insert(0, assistant.Passage(lesson, lesson.body[:200], 1.0))
                seen.add(lesson.id)
    return render(request, "search.html", {"title": "Search", "user": user, "q": q, "results": results})


# ------------------------------------------------------------------ quizzes and review
@app.get("/quiz/start", response_class=HTMLResponse)
def quiz_start_page(request: Request, subject: str, mode: str = "adaptive", topic: str | None = None,
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat = catalog()
    if subject not in cat.subjects:
        raise HTTPException(404)
    locked = mode == "exam" and certificates.status(db, cat, user.id, subject) == "locked"
    return render(request, "quiz_start.html", {"title": "Start a quiz", "user": user, "s": cat.subjects[subject],
                                               "mode": mode, "topic": topic, "locked": locked})


@app.post("/quiz/start", dependencies=[Depends(csrf)])
def quiz_start(request: Request, subject: str = Form(...), mode: str = Form("adaptive"), topic: str = Form(""),
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        attempt = quiz.start(db, catalog(), user.id, subject, mode, topic or None)
    except quiz.QuizError as exc:
        flash(request, str(exc), "danger")
        return RedirectResponse(f"/subjects/{subject}" if subject in catalog().subjects else "/dashboard", status_code=303)
    return RedirectResponse(f"/quiz/{attempt.id}", status_code=303)


def _own_attempt(db: Session, attempt_id: int, user: User):
    attempt = db.get(QuizAttempt, attempt_id)
    if not attempt or attempt.user_id != user.id:
        raise HTTPException(404)
    return attempt


@app.get("/quiz/{attempt_id}", response_class=HTMLResponse)
def quiz_page(request: Request, attempt_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat = catalog()
    attempt = _own_attempt(db, attempt_id, user)
    s = cat.subjects[attempt.subject_id]
    if attempt.finished_at:
        cert = db.scalar(select(Certificate).where(Certificate.user_id == user.id, Certificate.subject_id == s.id))
        return render(request, "quiz_result.html", {"title": "Quiz results", "user": user, "a": attempt, "s": s,
                                                    "cert": cert, "pass_mark": certificates.PASS_MARK})
    q = cat.questions[attempt.current_question]
    order = quiz.choice_order(f"{attempt.id}-{q.id}", len(q.choices))
    return render(request, "quiz.html", {"title": f"{s.title} quiz", "user": user, "a": attempt, "s": s, "q": q,
                                         "choices": [q.choices[i] for i in order], "n": len(attempt.answers) + 1})


@app.post("/quiz/{attempt_id}/answer", dependencies=[Depends(csrf)], response_class=HTMLResponse)
def quiz_answer(request: Request, attempt_id: int, question_id: str = Form(...), choice: int = Form(-1),
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    attempt = _own_attempt(db, attempt_id, user)
    try:
        fb = quiz.submit(db, catalog(), attempt, question_id, choice, today())
    except quiz.QuizError as exc:
        flash(request, str(exc), "danger")
        return RedirectResponse(f"/quiz/{attempt_id}", status_code=303)
    return render(request, "feedback.html", {"title": "Answer", "user": user, "fb": fb,
                                             "next_url": f"/quiz/{attempt_id}", "a": attempt})


@app.get("/review", response_class=HTMLResponse)
def review_page(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat = catalog()
    cards = srs.due_cards(db, user.id, today())
    cards = [c for c in cards if c.question_id in cat.questions]
    if not cards:
        upcoming = srs.due_by_day(db, user.id, today(), 7)
        return render(request, "review_done.html", {"title": "Review", "user": user, "upcoming": upcoming})
    card = cards[0]
    q = cat.questions[card.question_id]
    order = quiz.choice_order(f"review-{card.id}-{card.due}", len(q.choices))
    return render(request, "review.html", {"title": "Review", "user": user, "card": card, "q": q, "left": len(cards),
                                           "choices": [q.choices[i] for i in order]})


@app.post("/review/{card_id}", dependencies=[Depends(csrf)], response_class=HTMLResponse)
def review_answer(request: Request, card_id: int, choice: int = Form(-1), user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    card = db.get(ReviewCard, card_id)
    if not card or card.user_id != user.id:
        raise HTTPException(404)
    if card.due > today():
        return RedirectResponse("/review", status_code=303)
    try:
        fb = quiz.review_answer(db, catalog(), card, choice, today())
    except quiz.QuizError as exc:
        flash(request, str(exc), "danger")
        return RedirectResponse("/review", status_code=303)
    return render(request, "feedback.html", {"title": "Review", "user": user, "fb": fb, "next_url": "/review",
                                             "card": card})


# ------------------------------------------------------------------ assignments
@app.get("/assignments", response_class=HTMLResponse)
def assignments(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, "assignments.html", {"title": "Assignments", "user": user,
                                                "passed": progress.passed_assignments(db, user.id)})


@app.get("/assignments/{assignment_id}", response_class=HTMLResponse)
def assignment(request: Request, assignment_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a = catalog().assignments.get(assignment_id)
    if not a:
        raise HTTPException(404)
    last = db.scalar(select(Submission).where(Submission.user_id == user.id, Submission.assignment_id == a.id)
                     .order_by(Submission.submitted_at.desc()).limit(1))
    return render(request, "assignment.html", {"title": a.title, "user": user, "a": a, "schema": sqlcheck.SCHEMA_DOC,
                                               "query": last.query if last else "", "result": None, "last": last})


@app.post("/assignments/{assignment_id}", dependencies=[Depends(csrf)], response_class=HTMLResponse)
def submit_assignment(request: Request, assignment_id: str, query: str = Form(""), user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    a = catalog().assignments.get(assignment_id)
    if not a:
        raise HTTPException(404)
    query = query[:4000]
    result = sqlcheck.grade(query, a.solution, a.ordered)
    db.add(Submission(user_id=user.id, assignment_id=a.id, query=query, passed=result.passed, feedback=result.feedback))
    db.commit()
    return render(request, "assignment.html", {"title": a.title, "user": user, "a": a, "schema": sqlcheck.SCHEMA_DOC,
                                               "query": query, "result": result, "last": None})


# ------------------------------------------------------------------ planning and analytics
@app.get("/planner", response_class=HTMLResponse)
def planner_page(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, "planner.html", {"title": "Study planner", "user": user,
                                            "plan": planner.week_plan(db, catalog(), user, today())})


@app.get("/analytics", response_class=HTMLResponse)
def analytics(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat, day = catalog(), today()
    days = progress.activity_days(db, user.id)
    heat = [(day - timedelta(days=i), days.get(day - timedelta(days=i), 0)) for i in range(27, -1, -1)]
    return render(request, "analytics.html", {
        "title": "Analytics", "user": user, "topics": progress.topic_stats(db, cat, user.id),
        "subject_acc": progress.subject_accuracy(db, cat, user.id), "heat": heat, "max_heat": max([n for _, n in heat] + [1]),
        "attempts": progress.recent_attempts(db, user.id), "streak": progress.streak(days, day),
        "minutes": progress.study_minutes(cat, db, user.id), "done": len(progress.completed(db, user.id))})


@app.get("/assistant", response_class=HTMLResponse)
def assistant_page(request: Request, user: User = Depends(current_user)):
    return render(request, "assistant.html", {"title": "Study assistant", "user": user, "q": "", "reply": None,
                                              "ai": settings.ai_tutor})


@app.post("/assistant", dependencies=[Depends(csrf)], response_class=HTMLResponse)
def ask(request: Request, q: str = Form(""), user: User = Depends(current_user), db: Session = Depends(get_db)):
    reply = assistant.answer(q, db, catalog(), user, today())
    return render(request, "assistant.html", {"title": "Study assistant", "user": user, "q": q, "reply": reply,
                                              "ai": settings.ai_tutor})


# ------------------------------------------------------------------ certificates
@app.get("/certificates", response_class=HTMLResponse)
def certificates_page(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cat = catalog()
    mine = {c.subject_id: c for c in db.scalars(select(Certificate).where(Certificate.user_id == user.id))}
    states = {sid: certificates.status(db, cat, user.id, sid) for sid in cat.subjects}
    return render(request, "certificates.html", {"title": "Certificates", "user": user, "mine": mine, "states": states})


@app.get("/certificates/{code}.pdf")
def certificate_pdf(request: Request, code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cert = db.scalar(select(Certificate).where(Certificate.code == code, Certificate.user_id == user.id))
    if not cert:
        raise HTTPException(404)
    data = certificates.pdf(cert, catalog().subjects[cert.subject_id].title, user.name,
                            str(request.url_for("verify", code=code)))
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="certificate-{cert.subject_id}.pdf"'})


@app.get("/verify/{code}", response_class=HTMLResponse, name="verify")
def verify(request: Request, code: str, db: Session = Depends(get_db)):
    cert = db.scalar(select(Certificate).where(Certificate.code == code))
    return render(request, "verify.html", {"title": "Verify a certificate", "cert": cert,
                                           "subject": catalog().subjects.get(cert.subject_id) if cert else None},
                  status_code=200 if cert else 404)


@app.get("/api/health")
def health():
    cat = catalog()
    return {"status": "ok", "subjects": len(cat.subjects), "lessons": len(cat.lessons), "questions": len(cat.questions)}
