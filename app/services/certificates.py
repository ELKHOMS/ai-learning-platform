"""Certificates: finish every lesson of a subject, then score at least 80% on its exam."""
from __future__ import annotations

import io
import secrets

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..catalog import Catalog
from ..models import Certificate, LessonProgress

PASS_MARK = 0.8
EXAM_LENGTH = 10


def status(db: Session, cat: Catalog, user_id: int, subject_id: str) -> str:
    """earned | ready (all lessons done) | locked"""
    if db.scalar(select(Certificate.id).where(Certificate.user_id == user_id, Certificate.subject_id == subject_id)):
        return "earned"
    done = set(db.scalars(select(LessonProgress.lesson_id).where(LessonProgress.user_id == user_id)))
    return "ready" if all(lesson.id in done for lesson in cat.subjects[subject_id].lessons) else "locked"


def issue(db: Session, user_id: int, subject_id: str, score: float) -> Certificate | None:
    if score < PASS_MARK:
        return None
    existing = db.scalar(select(Certificate).where(Certificate.user_id == user_id, Certificate.subject_id == subject_id))
    if existing:
        return existing
    cert = Certificate(user_id=user_id, subject_id=subject_id, score=score, code=secrets.token_urlsafe(9))
    db.add(cert)
    return cert


def pdf(cert: Certificate, subject_title: str, name: str, verify_url: str) -> bytes:
    buf = io.BytesIO()
    w, h = landscape(A4)
    c = canvas.Canvas(buf, pagesize=(w, h))
    c.setTitle(f"Certificate: {subject_title}")
    c.setStrokeColor(colors.HexColor("#4f46e5"))
    c.setLineWidth(6)
    c.rect(1.2 * cm, 1.2 * cm, w - 2.4 * cm, h - 2.4 * cm)
    c.setFillColor(colors.HexColor("#4f46e5"))
    c.setFont("Helvetica-Bold", 14)
    c.drawCentredString(w / 2, h - 4 * cm, "LEARNPATH · CERTIFICATE OF COMPLETION")
    c.setFillColor(colors.HexColor("#0f172a"))
    c.setFont("Helvetica", 16)
    c.drawCentredString(w / 2, h - 6.2 * cm, "This certifies that")
    c.setFont("Helvetica-Bold", 34)
    c.drawCentredString(w / 2, h - 8 * cm, name)
    c.setFont("Helvetica", 16)
    c.drawCentredString(w / 2, h - 9.6 * cm, "completed every lesson and passed the final exam of")
    c.setFont("Helvetica-Bold", 26)
    c.drawCentredString(w / 2, h - 11.3 * cm, subject_title)
    c.setFont("Helvetica", 13)
    c.drawCentredString(w / 2, h - 12.8 * cm, f"Exam score {cert.score:.0%} · issued {cert.issued_at:%d %B %Y}")
    c.setFont("Helvetica", 10)
    c.setFillColor(colors.HexColor("#64748b"))
    c.drawCentredString(w / 2, 2.4 * cm, f"Certificate ID {cert.code} · verify at {verify_url}")
    c.showPage()
    c.save()
    return buf.getvalue()
