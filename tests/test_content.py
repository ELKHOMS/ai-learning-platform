import pytest

from app.catalog import ContentError, load_catalog


def test_catalog_is_complete(cat):
    assert len(cat.subjects) == 7
    assert len(cat.lessons) == 28
    assert len(cat.questions) == 70
    for s in cat.subjects.values():
        assert set(s.topics) == {q.topic for q in s.questions}, s.id  # every topic has questions
        for t in s.topics:
            assert {q.difficulty for q in s.questions if q.topic == t} - {1}, f"{t} needs harder questions"
    for p in cat.paths.values():
        assert all(sid in cat.subjects for sid in p.subject_ids)


def test_markdown_does_not_render_raw_html(cat, tmp_path):
    (tmp_path / "subjects").mkdir()
    (tmp_path / "paths.yaml").write_text("[]")
    (tmp_path / "subjects" / "x.yaml").write_text(
        "id: x\ntitle: X\ndescription: d\nlessons:\n  - {id: l1, title: T, topic: t, minutes: 1, body: '<script>alert(1)</script> **hi**'}\n")
    html = load_catalog(tmp_path).lessons["l1"].html
    assert "<script>" not in html and "<strong>hi</strong>" in html


def test_invalid_question_is_rejected(tmp_path):
    (tmp_path / "subjects").mkdir()
    (tmp_path / "paths.yaml").write_text("[]")
    (tmp_path / "subjects" / "x.yaml").write_text(
        "id: x\ntitle: X\ndescription: d\nlessons:\n  - {id: l1, title: T, topic: t, minutes: 1, body: b}\n"
        "questions:\n  - {id: q1, topic: t, difficulty: 2, prompt: p, choices: [a, b], answer: 5, explanation: e}\n")
    with pytest.raises(ContentError):
        load_catalog(tmp_path)
