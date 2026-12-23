"""Course content: learning paths, subjects, lessons, questions and assignments, loaded from YAML."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml
from markdown_it import MarkdownIt

from .config import settings

_md = MarkdownIt("commonmark", {"html": False}).enable("table")  # raw HTML in content is not rendered


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    topic: str
    minutes: int
    body: str
    subject_id: str
    order: int

    @property
    def html(self) -> str:
        return _md.render(self.body)


@dataclass(frozen=True)
class Question:
    id: str
    topic: str
    difficulty: int
    prompt: str
    choices: tuple[str, ...]
    answer: int
    explanation: str
    subject_id: str

    @property
    def prompt_html(self) -> str:
        return _md.renderInline(self.prompt)


@dataclass(frozen=True)
class Assignment:
    id: str
    title: str
    topic: str
    task: str
    solution: str
    ordered: bool
    subject_id: str


@dataclass(frozen=True)
class Subject:
    id: str
    title: str
    description: str
    lessons: tuple[Lesson, ...]
    questions: tuple[Question, ...]
    assignments: tuple[Assignment, ...] = ()

    @property
    def minutes(self) -> int:
        return sum(lesson.minutes for lesson in self.lessons)

    @property
    def topics(self) -> list[str]:
        seen: list[str] = []
        for lesson in self.lessons:
            if lesson.topic not in seen:
                seen.append(lesson.topic)
        return seen


@dataclass(frozen=True)
class LearningPath:
    id: str
    title: str
    description: str
    subject_ids: tuple[str, ...]


@dataclass
class Catalog:
    subjects: dict[str, Subject]
    paths: dict[str, LearningPath]
    lessons: dict[str, Lesson] = field(default_factory=dict)
    questions: dict[str, Question] = field(default_factory=dict)
    assignments: dict[str, Assignment] = field(default_factory=dict)
    topic_lessons: dict[str, list[Lesson]] = field(default_factory=dict)
    topic_subject: dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        for s in self.subjects.values():
            for lesson in s.lessons:
                self.lessons[lesson.id] = lesson
                self.topic_lessons.setdefault(lesson.topic, []).append(lesson)
                self.topic_subject[lesson.topic] = s.id
            for q in s.questions:
                self.questions[q.id] = q
            for a in s.assignments:
                self.assignments[a.id] = a

    def topic_title(self, topic: str) -> str:
        lessons = self.topic_lessons.get(topic)
        return lessons[0].title if lessons else topic

    def path_lessons(self, path_id: str) -> list[Lesson]:
        path = self.paths.get(path_id) or next(iter(self.paths.values()))
        return [lesson for sid in path.subject_ids for lesson in self.subjects[sid].lessons]


class ContentError(ValueError):
    pass


def load_catalog(content_dir: Path) -> Catalog:
    subjects: dict[str, Subject] = {}
    ids: set[str] = set()

    def unique(i: str) -> str:
        if i in ids:
            raise ContentError(f"Duplicate content id: {i}")
        ids.add(i)
        return i

    for f in sorted((content_dir / "subjects").glob("*.yaml")):
        raw = yaml.safe_load(f.read_text(encoding="utf-8"))
        sid = unique(raw["id"])
        lessons = tuple(Lesson(id=unique(x["id"]), title=x["title"], topic=x["topic"], minutes=int(x["minutes"]),
                               body=x["body"], subject_id=sid, order=i) for i, x in enumerate(raw["lessons"]))
        topics = {lesson.topic for lesson in lessons}
        questions = []
        for x in raw.get("questions", []):
            q = Question(id=unique(x["id"]), topic=x["topic"], difficulty=int(x["difficulty"]), prompt=x["prompt"],
                         choices=tuple(str(c) for c in x["choices"]), answer=int(x["answer"]),
                         explanation=x["explanation"], subject_id=sid)
            if not 0 <= q.answer < len(q.choices) or q.difficulty not in (1, 2, 3) or q.topic not in topics:
                raise ContentError(f"Invalid question {q.id}")
            questions.append(q)
        assignments = tuple(Assignment(id=unique(x["id"]), title=x["title"], topic=x["topic"], task=x["task"],
                                       solution=x["solution"], ordered=bool(x.get("ordered", True)), subject_id=sid)
                            for x in raw.get("assignments", []))
        subjects[sid] = Subject(id=sid, title=raw["title"], description=raw["description"], lessons=lessons,
                                questions=tuple(questions), assignments=assignments)
    paths = {}
    for x in yaml.safe_load((content_dir / "paths.yaml").read_text(encoding="utf-8")):
        missing = [s for s in x["subjects"] if s not in subjects]
        if missing:
            raise ContentError(f"Path {x['id']} names unknown subjects {missing}")
        paths[x["id"]] = LearningPath(id=x["id"], title=x["title"], description=x["description"],
                                      subject_ids=tuple(x["subjects"]))
    return Catalog(subjects=subjects, paths=paths)


@lru_cache(maxsize=1)
def catalog() -> Catalog:
    return load_catalog(settings.content_dir)
