"""Browser demo only: a one-click "continue as the demo learner" route.

The static demo has no server, so visitors cannot be handed a pre-made session.
This adds GET /demo-login to the running app: it signs the browser session in as
the synthetic demo learner created by app.seed_demo and goes to the dashboard.
It is registered only by the browser demo's boot code, never by the real app.
"""
from fastapi import Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from app import seed_demo
from app.db import SessionLocal
from app.main import app
from app.models import User


@app.get("/demo-login", include_in_schema=False)
def demo_login(request: Request) -> RedirectResponse:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == seed_demo.EMAIL))
    request.session.clear()
    if user is not None:
        request.session["uid"] = user.id
    return RedirectResponse("/dashboard" if user is not None else "/login", status_code=303)
