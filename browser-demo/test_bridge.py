"""The browser demo's request bridge, run on CPython against the real app.

Pyodide itself is exercised by build.sh + a browser; this checks the part that is
plain Python: ASGI dispatch, cookies, redirects and the demo sign-in route.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/demo.db"
os.environ["APP_SECRET_KEY"] = "test-key-for-the-browser-demo-bridge"
sys.path[:0] = [str(HERE), str(HERE.parent)]

import bridge  # noqa: E402

from app import seed_demo  # noqa: E402

seed_demo.build()
import demo_login  # noqa: E402,F401

bridge.load("asgi", "app.main:app")


def call(method, path, cookie=None):
    headers = [("host", "demo.example")] + ([("cookie", cookie)] if cookie else [])
    return asyncio.run(bridge.handle(method, path, "", headers, b""))


def test_login_page_renders():
    res = call("GET", "/login")
    assert res["status"] == 200 and b"Sign in" in res["body"]


def test_demo_login_sets_a_session_and_opens_the_dashboard():
    res = call("GET", "/demo-login")
    assert res["status"] == 303 and dict(res["headers"])["location"] == "/dashboard"
    cookie = next(v for k, v in res["headers"] if k.lower() == "set-cookie").split(";")[0]
    page = call("GET", "/dashboard", cookie)
    assert page["status"] == 200 and b"Dashboard" in page["body"]


def test_dashboard_needs_a_session():
    assert call("GET", "/dashboard")["status"] in (302, 303, 307)
