"""Password hashing (scrypt), CSRF tokens and sign-in throttling."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .models import LoginAttempt

N, R, P = 2**14, 8, 1
MAX_FAILURES = 5
WINDOW = timedelta(minutes=15)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, dklen=32)
    return f"scrypt${N}${R}${P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), digest)


def password_problems(password: str, email: str = "") -> list[str]:
    problems = []
    if len(password) < 10:
        problems.append("Use at least 10 characters.")
    if password.isdigit() or password.isalpha():
        problems.append("Mix letters with numbers or symbols.")
    if email and email.split("@")[0].lower() in password.lower():
        problems.append("Don't include your email name in the password.")
    return problems


def csrf_token(session: dict) -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def csrf_ok(session: dict, token: str | None) -> bool:
    return bool(token) and "csrf" in session and hmac.compare_digest(session["csrf"], token)


def locked(db: Session, email: str) -> bool:
    since = datetime.now(timezone.utc) - WINDOW
    n = db.scalar(select(func.count()).select_from(LoginAttempt)
                  .where(LoginAttempt.email == email.lower(), LoginAttempt.at >= since))
    return (n or 0) >= MAX_FAILURES


def record_failure(db: Session, email: str) -> None:
    db.add(LoginAttempt(email=email.lower()))
    db.commit()


def clear_failures(db: Session, email: str) -> None:
    db.execute(delete(LoginAttempt).where(LoginAttempt.email == email.lower()))
    db.commit()
