import os
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# Configure an isolated in-memory database before importing the app module.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["JANSEVA_ENV"] = "test"

from app.main import LOGIN_FAILURES, TOKENS, app  # noqa: E402
from app.models import Action, AuditLog, Complaint, Decision, SessionLocal  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database():
    TOKENS.clear()
    LOGIN_FAILURES.clear()
    with SessionLocal() as db:
        db.query(AuditLog).delete()
        db.query(Decision).delete()
        db.query(Action).delete()
        db.query(Complaint).delete()
        db.commit()
        seed(db)
    yield
    TOKENS.clear()
    LOGIN_FAILURES.clear()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    with TestClient(app, client=("127.0.0.1", 8765)) as test_client:
        yield test_client


@pytest.fixture
def auth_headers(client):
    response = client.post("/api/auth/demo-session")
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
