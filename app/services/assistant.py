"""Study assistant.

Local by default: it recognises a few questions about the learner's own progress, and answers content
questions by retrieving the closest lesson passages with TF-IDF. Nothing leaves the server.

Optional: with AI_TUTOR=1 and Anthropic credentials configured, content questions are answered by Claude,
grounded in the retrieved passages. If the call fails or is declined, the local answer is used.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel
from sqlalchemy.orm import Session

from ..catalog import Catalog, Lesson, _md
from ..config import settings
from ..models import User
from . import progress, recommend, srs

log = logging.getLogger(__name__)
MIN_SCORE = 0.08
# English stop words minus words that matter in these courses (SQL keywords such as WHERE, HAVING, NOT, NULL),
# plus filler words that would otherwise match any lesson.
_KEEP = {"where", "having", "select", "null", "distinct", "count", "sum", "mean", "case"}
_FILLER = {"best", "good", "better", "use", "used", "using", "way", "ways", "make", "like", "need", "want",
           "difference", "explain", "learn", "know", "does", "work", "works", "help", "tell", "thing", "things",
           "example", "examples", "means"}


@dataclass
class Passage:
    lesson: Lesson
    text: str
    score: float


@dataclass
class Reply:
    text: str
    sources: list[Lesson] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)  # (label, url)
    engine: str = "local"

    @property
    def html(self) -> str:
        return _md.render(self.text)  # raw HTML disabled, so model or content text can't inject markup


class _Index:
    def __init__(self, cat: Catalog):
        self.chunks: list[tuple[Lesson, str]] = []
        for lesson in cat.lessons.values():
            for para in re.split(r"\n\s*\n", lesson.body):
                para = para.strip()
                if len(para) > 30:
                    self.chunks.append((lesson, para))
        docs = [f"{lesson.title} {lesson.title} {text}" for lesson, text in self.chunks]
        from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
        stop = sorted((set(ENGLISH_STOP_WORDS) - _KEEP) | _FILLER)
        self.vec = TfidfVectorizer(stop_words=stop, ngram_range=(1, 2), sublinear_tf=True)
        self.matrix = self.vec.fit_transform(docs)

    def search(self, query: str, k: int = 4) -> list[Passage]:
        scores = linear_kernel(self.vec.transform([query]), self.matrix).ravel()
        best = scores.argsort()[::-1][:k]
        return [Passage(self.chunks[i][0], self.chunks[i][1], float(scores[i])) for i in best if scores[i] > 0]


_indexes: dict[int, tuple[Catalog, _Index]] = {}


def search(cat: Catalog, query: str, k: int = 4) -> list[Passage]:
    hit = _indexes.get(id(cat))
    if hit is None or hit[0] is not cat:  # built once per loaded catalog
        hit = _indexes[id(cat)] = (cat, _Index(cat))
    return hit[1].search(query, k)


INTENTS = [
    ("plan", re.compile(r"\b(what should i (study|learn|do)|what next|next step|recommend)", re.I)),
    ("weak", re.compile(r"\b(weak|struggl|bad at|worst)", re.I)),
    ("review", re.compile(r"\b(review|due|flashcard|spaced)", re.I)),
    ("progress", re.compile(r"\b(progress|how am i doing|streak|how far)", re.I)),
]


def _personal(intent: str, db: Session, cat: Catalog, user: User, today: date) -> Reply:
    if intent == "plan":
        recs = recommend.recommendations(db, cat, user, today, limit=3)
        if not recs:
            return Reply("You're all caught up. Pick any subject to explore, or take a practice quiz.")
        lines = "\n".join(f"{i + 1}. **{r.title}**: {r.reason}" for i, r in enumerate(recs))
        return Reply(f"Here's what I'd do next:\n\n{lines}", links=[(r.title, r.url) for r in recs])
    if intent == "weak":
        weak = progress.weak_topics(db, cat, user.id)
        if not weak:
            return Reply("No weak topics yet. A topic shows up here after at least 3 answers with low accuracy.")
        lines = "\n".join(f"- **{t.title}**: {t.correct}/{t.answered} correct" for t in weak[:4])
        return Reply(f"Your weakest topics:\n\n{lines}",
                     links=[(f"Practise {t.title}", f"/quiz/start?subject={t.subject_id}&topic={t.topic}")
                            for t in weak[:2]])
    if intent == "review":
        n = srs.due_count(db, user.id, today)
        return Reply(f"You have **{n}** review card{'s' if n != 1 else ''} due." if n
                     else "Nothing is due for review today.", links=[("Start reviewing", "/review")] if n else [])
    done = progress.completed(db, user.id)
    pp = progress.path_progress(cat, user, done)
    st = progress.streak(progress.activity_days(db, user.id), today)
    return Reply(f"You've completed **{pp.done} of {pp.total}** lessons in your path ({pp.pct:.0%}), "
                 f"and your streak is **{st} day{'s' if st != 1 else ''}**.", links=[("Open analytics", "/analytics")])


def _local_answer(question: str, passages: list[Passage]) -> Reply:
    good = [p for p in passages if p.score >= MIN_SCORE]
    if not good:
        return Reply("I couldn't find that in the course material. Try different words, or ask about a topic "
                     "the courses cover (Python, SQL, statistics, pandas, machine learning, Power BI, software development).")
    top = good[:2]
    body = "\n\n".join(f"From **{p.lesson.title}**:\n\n{p.text}" for p in top)
    lessons = list(dict.fromkeys(p.lesson for p in good))
    return Reply(body, sources=lessons, links=[(f"Open: {lesson.title}", f"/lessons/{lesson.id}") for lesson in lessons[:3]])


SYSTEM = (
    "You are a friendly tutor on a learning platform. Answer the learner's question using only the course "
    "passages provided. If they don't contain the answer, say so briefly and suggest which topic to study. "
    "Keep answers under 150 words, use a short code example when it helps, and name the lesson you drew from."
)


def _client():  # separated so tests can replace it
    import anthropic
    return anthropic.Anthropic()


def _ai_answer(question: str, passages: list[Passage]) -> str | None:
    """Ask Claude, grounded in the passages. Returns None when the AI tutor is off, fails or declines."""
    if not settings.ai_tutor:
        return None
    try:
        import anthropic
    except ImportError:
        log.warning("AI_TUTOR=1 but the anthropic package is not installed")
        return None
    context = "\n\n".join(f"<passage lesson=\"{p.lesson.title}\">\n{p.text}\n</passage>" for p in passages)
    try:
        response = _client().beta.messages.create(
            model=settings.ai_model,
            max_tokens=2048,  # short tutoring answers
            system=f"{SYSTEM}\n\nCourse passages:\n{context or '(none found)'}",
            messages=[{"role": "user", "content": question}],
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIConnectionError:
        log.warning("AI tutor unreachable; using the local answer")
        return None
    except anthropic.APIStatusError as exc:
        log.warning("AI tutor error %s; using the local answer", exc.status_code)
        return None
    if response.stop_reason == "refusal":
        return None
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    return text or None


def answer(question: str, db: Session, cat: Catalog, user: User, today: date) -> Reply:
    question = question.strip()[:500]
    if not question:
        return Reply("Ask me about a lesson, or try “what should I study next?”")
    for intent, pattern in INTENTS:
        if pattern.search(question):
            return _personal(intent, db, cat, user, today)
    passages = search(cat, question)
    local = _local_answer(question, passages)
    ai = _ai_answer(question, [p for p in passages if p.score >= MIN_SCORE])
    if ai:
        return Reply(ai, sources=local.sources, links=local.links, engine="claude")
    return local
