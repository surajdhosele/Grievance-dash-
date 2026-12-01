from __future__ import annotations

import csv
import hmac
import io
import ipaddress
import os
import re
import secrets
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .analysis import insights
from .models import Action, AuditLog, Base, Complaint, Decision, SessionLocal, engine
from .seed import seed


APP_ENV = os.getenv("JANSEVA_ENV", "development").strip().lower()
if APP_ENV == "production":
    configured_database = os.getenv("DATABASE_URL", "").strip()
    if not configured_database or configured_database.startswith("sqlite"):
        raise RuntimeError("Production mode requires an explicit managed DATABASE_URL; SQLite is demo-only")
TOKEN_TTL = timedelta(minutes=30)
AUTH_SCHEME = "bearer"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_XLSX_UNPACKED_BYTES = 25 * 1024 * 1024
MAX_IMPORT_ROWS = 5_000
REQUIRED_IMPORT_COLUMNS = {"complaint_id", "district", "department", "category", "status", "text"}
STATUSES = {"Pending", "Resolved", "Reopened"}
ACTION_STATUSES = {"Planned", "In progress", "Completed", "On hold"}
PRIORITIES = {"Low", "Medium", "High"}
CONTACT_PATTERN = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\b(?:\+?\d[\d ()-]{8,}\d)\b")

app = FastAPI(
    title="JANSEVA AI API",
    version="0.2.0",
    description="Synthetic grievance analytics MVP. Not connected to CM Helpline systems.",
    openapi_url="/openapi.json" if APP_ENV != "production" else None,
    docs_url="/docs" if APP_ENV != "production" else None,
    redoc_url=None,
)

allowed_origins = [
    origin.strip()
    for origin in os.getenv("JANSEVA_CORS_ORIGINS", "").split(",")
    if origin.strip()
]
if "*" in allowed_origins:
    raise RuntimeError("JANSEVA_CORS_ORIGINS must list exact origins; wildcard CORS is disabled")
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
        max_age=600,
    )

Base.metadata.create_all(engine)
with SessionLocal() as db:
    seed(db)

TOKENS: dict[str, tuple[dict[str, str], datetime]] = {}
LOGIN_FAILURES: dict[str, list[datetime]] = {}


def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=256)


class ActionIn(BaseModel):
    title: str = Field(min_length=6, max_length=240)
    district: str = Field(min_length=1, max_length=80)
    department: str = Field(min_length=1, max_length=100)
    owner: str = Field(default="Unassigned", max_length=120)
    due_date: date
    status: Literal["Planned", "In progress", "Completed", "On hold"] = "Planned"
    feedback: str = Field(default="", max_length=2_000)


class DecisionIn(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    decision: str = Field(min_length=1, max_length=1_000)


def _issue_token(email: str) -> str:
    now = datetime.now(timezone.utc)
    # Opportunistically discard expired sessions so the in-memory registry stays bounded.
    for key, (_, expires_at) in list(TOKENS.items()):
        if expires_at <= now:
            TOKENS.pop(key, None)
    token = secrets.token_urlsafe(32)
    TOKENS[token] = ({"role": "admin", "email": email}, now + TOKEN_TTL)
    return token


def _is_loopback_request(request: Request) -> bool:
    client_host = request.client.host if request.client else ""
    try:
        return ipaddress.ip_address(client_host).is_loopback
    except ValueError:
        return False


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'",
    )
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.post("/api/auth/demo-session")
def demo_session(request: Request):
    """Issue the no-login demo session only to a local development browser."""
    if APP_ENV == "production" or not _is_loopback_request(request):
        raise HTTPException(status_code=404, detail="Demo sessions are only available locally")
    token = _issue_token("local-demo@janseva.local")
    return {"access_token": token, "token_type": AUTH_SCHEME, "role": "admin"}


@app.post("/api/auth/login")
def login(body: Login, request: Request):
    if APP_ENV == "production":
        raise HTTPException(status_code=404, detail="Connect a managed identity provider before enabling production API access")
    client_host = request.client.host if request.client else "unknown"
    now = datetime.now(timezone.utc)
    recent = [when for when in LOGIN_FAILURES.get(client_host, []) if when > now - timedelta(minutes=15)]
    LOGIN_FAILURES[client_host] = recent
    if len(recent) >= 5:
        raise HTTPException(status_code=429, detail="Too many failed sign-in attempts. Try again in 15 minutes.")
    expected_email = os.getenv("JANSEVA_DEMO_EMAIL", "")
    expected_password = os.getenv("JANSEVA_DEMO_PASSWORD", "")
    if not expected_email or not expected_password:
        raise HTTPException(status_code=503, detail="Configure JANSEVA_DEMO_EMAIL and JANSEVA_DEMO_PASSWORD")
    valid_email = hmac.compare_digest(body.email.encode(), expected_email.encode())
    valid_password = hmac.compare_digest(body.password.encode(), expected_password.encode())
    if not (valid_email and valid_password):
        recent.append(now)
        LOGIN_FAILURES[client_host] = recent
        raise HTTPException(status_code=401, detail="Invalid credentials")
    LOGIN_FAILURES.pop(client_host, None)
    token = _issue_token(expected_email)
    return {"access_token": token, "token_type": AUTH_SCHEME, "role": "admin"}


def current_user(authorization: str | None = Header(default=None)) -> dict[str, str]:
    scheme, separator, token = (authorization or "").partition(" ")
    if not separator or scheme.lower() != AUTH_SCHEME or not token:
        raise HTTPException(status_code=401, detail="Login required")
    session = TOKENS.get(token)
    if session is None:
        raise HTTPException(status_code=401, detail="Login required")
    user, expires_at = session
    if expires_at <= datetime.now(timezone.utc):
        TOKENS.pop(token, None)
        raise HTTPException(status_code=401, detail="Session expired")
    return user


def dto(complaint: Complaint) -> dict:
    return {
        "id": complaint.id,
        "created_at": complaint.created_at.isoformat(),
        "district": complaint.district,
        "department": complaint.department,
        "category": complaint.category,
        "status": complaint.status,
        "repeat": complaint.repeat,
        "area": complaint.area,
        "text": complaint.text,
        "language": complaint.language,
        "priority": complaint.priority,
    }


def audit(db: Session, user: dict[str, str], event: str, target: str) -> None:
    db.add(AuditLog(actor=user["email"], event=event, target=target))


@app.get("/api/complaints")
def complaints(
    district: str | None = None,
    department: str | None = None,
    status: Literal["Pending", "Resolved", "Reopened"] | None = None,
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(db_session),
    _: dict[str, str] = Depends(current_user),
):
    query = db.query(Complaint)
    if district:
        query = query.filter(Complaint.district == district[:80])
    if department:
        query = query.filter(Complaint.department == department[:100])
    if status:
        query = query.filter(Complaint.status == status)
    rows = query.order_by(Complaint.created_at.desc()).limit(2_000).all()
    if q:
        needle = q.casefold()
        rows = [c for c in rows if needle in (c.id + c.text + c.category + c.area).casefold()]
    return [dto(c) for c in rows]


@app.get("/api/analytics/overview")
def overview(db: Session = Depends(db_session), _: dict[str, str] = Depends(current_user)):
    rows = db.query(Complaint).all()
    total = len(rows)
    return {
        "total": total,
        "resolved": sum(c.status == "Resolved" for c in rows),
        "pending": sum(c.status == "Pending" for c in rows),
        "reopened": sum(c.status == "Reopened" for c in rows),
        "repeat_pct": round(100 * sum(c.repeat for c in rows) / total) if total else 0,
        "departments": dict(Counter(c.department for c in rows)),
        "districts": dict(Counter(c.district for c in rows)),
    }


@app.get("/api/insights")
def get_insights(db: Session = Depends(db_session), _: dict[str, str] = Depends(current_user)):
    return insights(db.query(Complaint).all())


@app.get("/api/actions")
def get_actions(db: Session = Depends(db_session), _: dict[str, str] = Depends(current_user)):
    fields = ("id", "title", "district", "department", "owner", "due_date", "status", "feedback")
    return [{key: getattr(action, key) for key in fields} for action in db.query(Action).order_by(Action.id.desc()).all()]


@app.post("/api/actions", status_code=201)
def create_action(body: ActionIn, db: Session = Depends(db_session), user: dict[str, str] = Depends(current_user)):
    values = body.model_dump()
    values["due_date"] = body.due_date.isoformat()
    action = Action(**values)
    db.add(action)
    db.flush()
    audit(db, user, "action.created", str(action.id))
    db.commit()
    db.refresh(action)
    return {"id": action.id, "status": action.status}


@app.patch("/api/actions/{action_id}")
def update_action(
    action_id: int,
    status: Literal["Planned", "In progress", "Completed", "On hold"],
    feedback: str = Query(default="", max_length=2_000),
    db: Session = Depends(db_session),
    user: dict[str, str] = Depends(current_user),
):
    action = db.get(Action, action_id)
    if action is None:
        raise HTTPException(status_code=404, detail="Action not found")
    action.status = status
    action.feedback = feedback
    audit(db, user, "action.updated", str(action_id))
    db.commit()
    return {"ok": True}


@app.get("/api/recommendation-decisions")
def get_decisions(db: Session = Depends(db_session), _: dict[str, str] = Depends(current_user)):
    return {item.key: item.decision for item in db.query(Decision).all()}


@app.put("/api/recommendation-decisions")
def put_decision(body: DecisionIn, db: Session = Depends(db_session), user: dict[str, str] = Depends(current_user)):
    item = db.get(Decision, body.key) or Decision(key=body.key, decision=body.decision)
    item.decision = body.decision
    db.add(item)
    audit(db, user, "recommendation.decision", body.key)
    db.commit()
    return {"ok": True}


@app.post("/api/demo/reset")
def reset_demo(db: Session = Depends(db_session), user: dict[str, str] = Depends(current_user)):
    db.query(Decision).delete()
    db.query(Action).delete()
    db.query(Complaint).delete()
    db.commit()
    seed(db)
    audit(db, user, "demo.reset", "synthetic-dataset")
    db.commit()
    return {"ok": True, "data": "synthetic demo restored"}


@app.get("/api/audit")
def get_audit(db: Session = Depends(db_session), _: dict[str, str] = Depends(current_user)):
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(200).all()
    return [
        {"id": row.id, "actor": row.actor, "event": row.event, "target": row.target, "created_at": row.created_at.isoformat()}
        for row in rows
    ]


def _validate_xlsx_container(raw: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            if len(members) > 1_000 or sum(item.file_size for item in members) > MAX_XLSX_UNPACKED_BYTES:
                raise HTTPException(status_code=400, detail="Excel file expands beyond the allowed size")
            for item in members:
                if item.file_size > max(1_000_000, item.compress_size * 100):
                    raise HTTPException(status_code=400, detail="Excel file compression ratio is too large")
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=400, detail="Invalid Excel file") from exc


def _read_import_rows(raw: bytes, filename: str) -> list[dict]:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Upload must be 5 MB or smaller")
    suffix = Path(filename or "").suffix.lower()
    try:
        if suffix == ".csv":
            reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
            header = next(reader, [])
            headers = [value.strip().lower() for value in header]
            if not headers or len(headers) > 32 or any(not value for value in headers) or len(headers) != len(set(headers)):
                raise HTTPException(status_code=400, detail="CSV column names must be present and unique")
            missing = REQUIRED_IMPORT_COLUMNS - set(headers)
            if missing:
                raise HTTPException(status_code=400, detail="Required columns: " + ", ".join(sorted(REQUIRED_IMPORT_COLUMNS)))
            result = []
            for line, values in enumerate(reader, start=2):
                if not values or all(not value.strip() for value in values):
                    continue
                if len(result) >= MAX_IMPORT_ROWS:
                    raise HTTPException(status_code=413, detail="Upload is limited to 5,000 records")
                if len(values) != len(headers):
                    raise HTTPException(status_code=400, detail=f"CSV row {line} has a different number of columns")
                result.append(dict(zip(headers, values)))
            return result
        if suffix in {".xlsx", ".xls"}:
            if suffix == ".xlsx":
                _validate_xlsx_container(raw)
            import pandas as pd

            frame = pd.read_excel(io.BytesIO(raw), nrows=MAX_IMPORT_ROWS + 1).fillna("")
            if len(frame.index) > MAX_IMPORT_ROWS:
                raise HTTPException(status_code=413, detail="Upload is limited to 5,000 records")
            frame.columns = [str(column).strip().lower() for column in frame.columns]
            if len(frame.columns) != len(set(frame.columns)):
                raise HTTPException(status_code=400, detail="Excel column names must be unique")
            missing = REQUIRED_IMPORT_COLUMNS - set(frame.columns)
            if missing:
                raise HTTPException(status_code=400, detail="Required columns: " + ", ".join(sorted(REQUIRED_IMPORT_COLUMNS)))
            return frame.to_dict(orient="records")
    except HTTPException:
        raise
    except (UnicodeDecodeError, csv.Error, ValueError, OSError, zipfile.LargeZipFile) as exc:
        raise HTTPException(status_code=400, detail="Could not read dataset. Check the file format and encoding.") from exc
    except Exception as exc:
        # Keep parser/library details out of the response because they can reveal server internals.
        raise HTTPException(status_code=400, detail="Could not read dataset. Check the file format and encoding.") from exc
    raise HTTPException(status_code=400, detail="Upload a CSV or Excel file")


def _clean_text(value: str) -> str:
    return CONTACT_PATTERN.sub("[REDACTED]", value)


def _bounded(value: object, field: str, limit: int, *, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise HTTPException(status_code=400, detail="Required complaint fields cannot be empty")
    if len(text) > limit:
        raise HTTPException(status_code=400, detail=f"{field} must be {limit} characters or fewer")
    return text


@app.post("/api/complaints/import")
async def import_complaints(
    file: UploadFile = File(...),
    db: Session = Depends(db_session),
    user: dict[str, str] = Depends(current_user),
):
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    rows = _read_import_rows(raw, file.filename or "")
    existing = {item[0] for item in db.query(Complaint.id).all()}
    prepared: list[Complaint] = []
    seen = set(existing)
    for row in rows:
        values = {str(key).strip().lower(): value for key, value in row.items() if key is not None}
        complaint_id = _bounded(values.get("complaint_id"), "complaint_id", 40, required=True)
        district = _bounded(values.get("district"), "district", 80, required=True)
        department = _bounded(values.get("department"), "department", 100, required=True)
        category = _bounded(values.get("category"), "category", 120, required=True)
        status = _bounded(values.get("status"), "status", 40, required=True)
        if status not in STATUSES:
            raise HTTPException(status_code=400, detail="Status must be Pending, Resolved, or Reopened")
        text = _bounded(values.get("text"), "text", 10_000, required=True)
        area = _bounded(values.get("area") or "Aggregated area", "area", 120)
        language = _bounded(values.get("language") or "Unknown", "language", 20)
        priority = _bounded(values.get("priority") or "Medium", "priority", 20)
        if priority not in PRIORITIES:
            raise HTTPException(status_code=400, detail="Priority must be Low, Medium, or High")
        if complaint_id in seen:
            continue
        seen.add(complaint_id)
        created_raw = str(values.get("created_at") or date.today().isoformat()).strip()
        try:
            created_at = datetime.fromisoformat(created_raw[:10])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="created_at must use YYYY-MM-DD format") from exc
        repeat = str(values.get("repeat") or "false").strip().lower() in {"true", "1", "yes"}
        prepared.append(
            Complaint(
                id=complaint_id,
                created_at=created_at,
                district=_clean_text(district),
                department=_clean_text(department),
                category=_clean_text(category),
                status=status,
                repeat=repeat,
                area=_clean_text(area),
                text=_clean_text(text),
                language=language,
                priority=priority,
            )
        )
    try:
        db.add_all(prepared)
        audit(db, user, "complaints.imported", str(len(prepared)))
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=400, detail="Could not save imported records")
    return {"inserted": len(prepared), "message": "Duplicates skipped; contact details redacted."}


@app.get("/health")
def health():
    return {"status": "ok", "data": "synthetic demo"}


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(FRONTEND / "index.html")


app.mount("/", StaticFiles(directory=FRONTEND), name="frontend")
