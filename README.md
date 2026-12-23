# LearnPath: an adaptive learning platform

A web platform for learning data and software skills that **adapts to the learner**: quizzes pick questions at the
right difficulty, mistakes come back on a spaced-repetition schedule, weak topics are detected from answers, a
weekly planner fits the work into the time the learner has, and SQL assignments are graded automatically.

Built with **FastAPI, SQLAlchemy and PostgreSQL**, server-rendered with Jinja and Bootstrap. The study assistant
works fully offline; an optional Claude-powered tutor can be switched on.

**Live demo: [elkhoms-learnpath.pages.dev](https://elkhoms-learnpath.pages.dev)**. The real FastAPI app runs inside your browser
(Python compiled to WebAssembly), signed in as the synthetic demo learner. The first visit takes about a minute to
download Python; see [browser-demo/](browser-demo/README.md) for how it works.

![How the adaptive quiz picks questions](docs/images/adaptive_model.png)

## Features

* **Learning paths**: Data Analyst, Machine Learning Engineer and Software Developer, built from 7 subjects
  (Python, SQL, Statistics, Data Analysis with pandas, Machine Learning, Power BI, Software Development):
  **28 lessons, 70 questions and 3 SQL assignments**, all written for this project.
* **Lessons** with progress tracking, **notes**, **bookmarks** and full-text **search**.
* **Adaptive quizzes**, **topic practice** and **certificate exams** (all lessons done + 80% → PDF certificate
  with a public verification link).
* **Spaced repetition** of every missed question (SM-2).
* **Weak-topic detection** and **recommendations** that say why ("you answered 2 of 8 right on this topic").
* **Weekly study planner** within a daily time budget.
* **Auto-graded SQL assignments** against a sample shop database.
* **Analytics**: streak, 4-week activity, accuracy by subject, mastery by topic, quiz history.
* **Study assistant**: answers questions about the learner's own progress, and content questions from the lessons.

![Mastery by topic for the demo learner](docs/images/demo_mastery.png)

## How the smart parts work

| Part | Method | Code |
|---|---|---|
| Adaptive quiz | One-parameter logistic (Rasch/Elo-style) model. Each learner has an ability per topic; questions are easy/medium/hard (−1/0/+1). After each answer the ability moves by `k × (outcome − predicted)`, with `k` shrinking as evidence grows. The next question is the one with predicted success closest to **70%**. | `app/services/adaptive.py` |
| Review schedule | **SM-2**: a miss is due tomorrow; then 1 day, 6 days, then the previous gap × ease; ease adapts to how hard the card is. | `app/services/srs.py` |
| Weak topics | At least 3 answers and accuracy below 60% or mastery below 40%. | `app/services/progress.py` |
| Recommendations | Ordered rules: due reviews → weak topics (practice + the lesson behind it) → next lesson in the path → an assignment on a studied topic → a certificate exam that's unlocked. | `app/services/recommend.py` |
| Planner | Per day: due reviews (1 min each), weak-topic practice every other day, then path lessons in order until the daily budget is used. | `app/services/planner.py` |
| Assistant | Intent rules for progress questions; TF-IDF retrieval over lesson paragraphs for content questions, with a threshold so off-topic questions get an honest "not in the course". | `app/services/assistant.py` |
| Exams | Not adaptive, so scores are comparable: questions are spread evenly across the subject's topics. | `app/services/quiz.py` |

### SQL auto-grading safety

The learner's query runs in a private in-memory SQLite database. An authorizer allows **reading only** (no
INSERT/UPDATE/DELETE, ATTACH or PRAGMA), only one `SELECT`/`WITH` statement is accepted, a progress handler stops
runaway queries (including infinite recursive CTEs), and results are capped at 500 rows. The result is compared
with the reference solution's result (order-sensitive when the task asks for an order), with feedback such as
"right rows, wrong order".

### Optional Claude tutor

With `AI_TUTOR=1`, content questions are answered by Claude (`claude-opus-5-6` by default, set with
`AI_TUTOR_MODEL`), **grounded in the retrieved lesson passages**. The request uses server-side refusal fallbacks.
If the call fails or is declined, the local answer is shown instead, so the assistant never breaks. Progress
questions are always answered locally, and no learner data other than the question is sent.

```bash
pip install -r requirements-ai.txt
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
AI_TUTOR=1 uvicorn app.main:app
```

Claude Opus 5.6 needs 30-day data retention on the Anthropic account; under zero data retention, set
`AI_TUTOR_MODEL=claude-opus-5-5`.

## Security

* Passwords hashed with **scrypt**; minimum strength rules; sign-in locked for 15 minutes after 5 failures.
* Signed session cookies, a new session on sign-in, **CSRF tokens** on every form, safe `next` redirects.
* Every record is checked against the signed-in learner (another learner's quiz returns 404).
* Lesson Markdown and the AI tutor's answers are rendered with raw HTML disabled.
* `APP_SECRET_KEY` is required in production; secrets only come from environment variables (`.env.example`).

## Architecture

```
app/
  main.py          routes (pages), auth, CSRF, security headers
  models.py        users, lesson progress, quiz attempts and answers, topic skills, review cards,
                   notes, bookmarks, SQL submissions, certificates, sign-in attempts
  catalog.py       loads and validates content/*.yaml (paths, subjects, lessons, questions, assignments)
  services/        adaptive, srs, quiz, progress, recommend, planner, assistant, sqlcheck, certificates
  templates/       Jinja pages (responsive Bootstrap 5, accessible forms and labels)
  seed_demo.py     synthetic demo learner
content/           all course content as YAML + Markdown; add a subject by adding a file
tests/             35 tests: content, algorithms, SQL sandbox, page flows, security
```

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                 # optional; without DATABASE_URL a local SQLite file is used
python -m app.seed_demo              # demo learner: demo@learnpath.example / demo-pass-2025
uvicorn app.main:app --reload
```

Or with PostgreSQL in Docker: `docker compose up --build`, then `docker compose exec web python -m app.seed_demo`.

The demo learner's history (answers, streak, review cards) is **synthetic**, generated with a fixed seed so every
page has something to show.

## Tests

```bash
ruff check .
pytest -q                                                                    # SQLite
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/learnpath pytest -q   # PostgreSQL
```

All 35 tests pass on SQLite and PostgreSQL 16. The Claude tutor is tested with a stub client, so tests never call
the API. CI runs lint and both test suites.

## Screenshots

Page screenshots are still to be added under `docs/images/`. The charts above come from
`python scripts/make_readme_images.py`.

## Ideas for later

* Arabic interface and lessons
* More question types (code completion, ordering steps)
* Item difficulty learned from all learners' answers instead of fixed easy/medium/hard
* Email reminders when reviews are due

## License

MIT
