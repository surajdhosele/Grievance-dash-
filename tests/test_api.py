from datetime import datetime, timedelta, timezone

from app import main
from app.main import LOGIN_FAILURES, TOKENS
from app.models import Action, Complaint, SessionLocal


def test_public_health_and_security_headers(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_api_requires_bearer_token(client):
    response = client.get("/api/analytics/overview")
    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"


def test_local_demo_session_works_but_remote_session_is_hidden(client):
    token_response = client.post("/api/auth/demo-session")
    assert token_response.status_code == 200
    assert client.get(
        "/api/analytics/overview",
        headers={"Authorization": f"Bearer {token_response.json()['access_token']}"},
    ).status_code == 200

    remote = client.__class__(client.app, client=("198.51.100.10", 8765))
    assert remote.post("/api/auth/demo-session").status_code == 404


def test_demo_session_is_disabled_in_production(client, monkeypatch):
    monkeypatch.setattr(main, "APP_ENV", "production")
    assert client.post("/api/auth/demo-session").status_code == 404
    assert client.post("/api/auth/login", json={"email": "x@example.test", "password": "anything"}).status_code == 404


def test_token_expires_and_is_removed(client, auth_headers):
    token = auth_headers["Authorization"].split(" ", 1)[1]
    user, _ = TOKENS[token]
    TOKENS[token] = (user, datetime.now(timezone.utc) - timedelta(seconds=1))
    response = client.get("/api/analytics/overview", headers=auth_headers)
    assert response.status_code == 401
    assert token not in TOKENS


def test_login_needs_explicit_credentials_and_limits_failures(client, monkeypatch):
    monkeypatch.delenv("JANSEVA_DEMO_EMAIL", raising=False)
    monkeypatch.delenv("JANSEVA_DEMO_PASSWORD", raising=False)
    body = {"email": "officer@example.test", "password": "wrong"}
    assert client.post("/api/auth/login", json=body).status_code == 503

    monkeypatch.setenv("JANSEVA_DEMO_EMAIL", "officer@example.test")
    monkeypatch.setenv("JANSEVA_DEMO_PASSWORD", "a-long-test-password")
    for _ in range(5):
        assert client.post("/api/auth/login", json=body).status_code == 401
    assert client.post("/api/auth/login", json=body).status_code == 429
    assert len(LOGIN_FAILURES["127.0.0.1"]) == 5


def test_login_issues_session_with_configured_credentials(client, monkeypatch):
    monkeypatch.setenv("JANSEVA_DEMO_EMAIL", "officer@example.test")
    monkeypatch.setenv("JANSEVA_DEMO_PASSWORD", "a-long-test-password")
    response = client.post("/api/auth/login", json={
        "email": "officer@example.test",
        "password": "a-long-test-password",
    })
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"


def test_cors_does_not_allow_arbitrary_origins(client):
    response = client.get("/health", headers={"Origin": "https://attacker.example"})
    assert "access-control-allow-origin" not in response.headers


def test_overview_and_complaints_require_auth_and_return_seeded_data(client, auth_headers):
    overview = client.get("/api/analytics/overview", headers=auth_headers)
    assert overview.status_code == 200
    assert overview.json()["total"] == 12
    complaints = client.get("/api/complaints?status=Pending", headers=auth_headers)
    assert complaints.status_code == 200
    assert all(row["status"] == "Pending" for row in complaints.json())


def test_invalid_complaint_status_is_rejected(client, auth_headers):
    assert client.get("/api/complaints?status=Anything", headers=auth_headers).status_code == 422


def test_actions_validate_lengths_dates_and_status(client, auth_headers):
    body = {
        "title": "Inspect water pressure",
        "district": "Bhopal",
        "department": "Water Supply",
        "due_date": "2027-01-15",
        "status": "Planned",
    }
    created = client.post("/api/actions", json=body, headers=auth_headers)
    assert created.status_code == 201
    assert client.patch(
        f"/api/actions/{created.json()['id']}?status=Completed",
        headers=auth_headers,
    ).json() == {"ok": True}
    assert client.post("/api/actions", json={**body, "due_date": "tomorrow"}, headers=auth_headers).status_code == 422
    assert client.post("/api/actions", json={**body, "title": "short"}, headers=auth_headers).status_code == 422
    assert client.patch("/api/actions/1?status=Unknown", headers=auth_headers).status_code == 422
    assert client.patch("/api/actions/1?status=Planned&feedback=" + "x" * 2001, headers=auth_headers).status_code == 422


def test_decision_fields_are_bounded(client, auth_headers):
    assert client.put("/api/recommendation-decisions", json={"key": "x" * 301, "decision": "accept"}, headers=auth_headers).status_code == 422
    assert client.put("/api/recommendation-decisions", json={"key": "pattern", "decision": "x" * 1001}, headers=auth_headers).status_code == 422


def test_csv_import_redacts_contacts_and_skips_duplicates(client, auth_headers):
    csv = (
        "complaint_id,district,department,category,status,text,area,priority\n"
        'TEST-1,Bhopal,Water Supply,Leakage,Pending,"Email me at person@example.test or call 555 123 4567",Zone 1,High\n'
        'TEST-1,Bhopal,Water Supply,Leakage,Pending,"Duplicate row",Zone 1,High\n'
    )
    response = client.post(
        "/api/complaints/import",
        files={"file": ("records.csv", csv.encode(), "text/csv")},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["inserted"] == 1
    imported = client.get("/api/complaints?q=TEST-1", headers=auth_headers).json()[0]
    assert "person@example.test" not in imported["text"]
    assert "555 123 4567" not in imported["text"]
    assert imported["text"].count("[REDACTED]") == 2


def test_invalid_csv_does_not_partially_insert(client, auth_headers):
    csv = (
        "complaint_id,district,department,category,status,text\n"
        "VALID-1,Bhopal,Water Supply,Leakage,Pending,Some text\n"
        "INVALID-1,Bhopal,Water Supply,Leakage,Invalid,Some text\n"
    )
    response = client.post(
        "/api/complaints/import",
        files={"file": ("records.csv", csv.encode(), "text/csv")},
        headers=auth_headers,
    )
    assert response.status_code == 400
    with SessionLocal() as db:
        assert db.get(Complaint, "VALID-1") is None


def test_upload_limits_and_parser_errors_are_generic(client, auth_headers):
    too_large = b"x" * (5 * 1024 * 1024 + 1)
    response = client.post(
        "/api/complaints/import",
        files={"file": ("large.csv", too_large, "text/csv")},
        headers=auth_headers,
    )
    assert response.status_code == 413
    assert "5 MB" in response.json()["detail"]

    bad_excel = client.post(
        "/api/complaints/import",
        files={"file": ("bad.xlsx", b"not a spreadsheet", "application/octet-stream")},
        headers=auth_headers,
    )
    assert bad_excel.status_code == 400
    assert "Traceback" not in bad_excel.text


def test_upload_rejects_excess_rows_and_bad_priority(client, auth_headers):
    header = "complaint_id,district,department,category,status,text\n"
    rows = "".join(f"ROW-{i},Bhopal,Water Supply,Leakage,Pending,Some text\n" for i in range(5001))
    response = client.post(
        "/api/complaints/import",
        files={"file": ("rows.csv", (header + rows).encode(), "text/csv")},
        headers=auth_headers,
    )
    assert response.status_code == 413

    bad_priority = "complaint_id,district,department,category,status,text,priority\nBAD-1,Bhopal,Water Supply,Leakage,Pending,Text,<img>\n"
    response = client.post(
        "/api/complaints/import",
        files={"file": ("priority.csv", bad_priority.encode(), "text/csv")},
        headers=auth_headers,
    )
    assert response.status_code == 400


def test_api_pagination_cap_limits_complaint_response(client, auth_headers):
    response = client.get("/api/complaints?q=" + "x" * 201, headers=auth_headers)
    assert response.status_code == 422
