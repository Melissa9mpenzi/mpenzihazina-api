import os
import tempfile

# Must be set before the app is imported.
_db = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_db}"
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-for-hs256-signing"
os.environ["CODE_PEPPER"] = "test-pepper"
os.environ["PUBLIC_BASE_URL"] = "http://testserver"

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.db import Base, engine
from app.main import app


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def codes(monkeypatch):
    """Captures login codes instead of emailing them."""
    sent = {}
    monkeypatch.setattr(auth, "send_login_code", lambda email, code: sent.__setitem__(email, code))
    return sent


@pytest.fixture()
def login(client, codes):
    def _login(email):
        assert client.post("/v1/auth/request-code", json={"email": email}).status_code == 200
        r = client.post("/v1/auth/verify-code", json={"email": email, "code": codes[email]})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}
    return _login
