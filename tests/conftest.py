import os
import re
import tempfile

import pytest

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ["APP_DEBUG"] = "1"
os.environ.pop("AI_TUTOR", None)

from fastapi.testclient import TestClient  # noqa: E402

from app.catalog import catalog  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402

PW = "Good-pass-2025"


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def db():
    with SessionLocal() as s:
        yield s


@pytest.fixture
def cat():
    return catalog()


def token(client, url="/login"):
    return re.search(r'name="csrf_token" value="([^"]+)"', client.get(url).text).group(1)


def register(client, email="sara@example.com", name="Sara", path_id="data-analyst"):
    r = client.post("/register", data={"name": name, "email": email, "password": PW, "path_id": path_id,
                                       "csrf_token": token(client, "/register")}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def user_client(client):
    register(client)
    return client
