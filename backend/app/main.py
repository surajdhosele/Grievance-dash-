from datetime import datetime
from collections import Counter
import csv, io, os, re, secrets
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session
from .models import Base, engine, SessionLocal, Complaint, Action, Decision, AuditLog
from .seed import seed
from .analysis import insights

app = FastAPI(title="JANSEVA AI API", version="0.1.0", description="Synthetic grievance analytics MVP. Not connected to CM Helpline systems.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
Base.metadata.create_all(engine)
with SessionLocal() as db: seed(db)
TOKENS = {}

def db_session():
    db = SessionLocal()
    try: yield db
    finally: db.close()

class Login(BaseModel): email: str; password: str
class ActionIn(BaseModel): title: str; district: str; department: str; owner: str = "Unassigned"; due_date: str; status: str = "Planned"; feedback: str = ""

@app.post("/api/auth/login")
def login(body: Login):
    if body.email != os.getenv("JANSEVA_DEMO_EMAIL", "admin@janseva.demo") or body.password != os.getenv("JANSEVA_DEMO_PASSWORD", "JansevaDemo!181"):
        raise HTTPException(401, "Invalid credentials")
    token = secrets.token_urlsafe(32); TOKENS[token] = {"role":"admin", "email": body.email}
    return {"access_token": token, "token_type":"bearer", "role":"admin"}

def current_user(authorization: str | None = Header(default=None)):
    token = authorization.removeprefix("Bearer ") if authorization else ""
    if token not in TOKENS: raise HTTPException(401, "Login required")
    return TOKENS[token]

def dto(c): return {"id":c.id,"created_at":c.created_at.isoformat(),"district":c.district,"department":c.department,"category":c.category,"status":c.status,"repeat":c.repeat,"area":c.area,"text":c.text,"language":c.language,"priority":c.priority}
def audit(db, user, event, target):
    db.add(AuditLog(actor=user.get("email", "unknown"), event=event, target=target))

@app.get("/api/complaints")
def complaints(district: str | None=None, department: str | None=None, status: str | None=None, q: str | None=None, db: Session=Depends(db_session), _=Depends(current_user)):
    query=db.query(Complaint)
    if district: query=query.filter(Complaint.district==district)
    if department: query=query.filter(Complaint.department==department)
    if status: query=query.filter(Complaint.status==status)
    rows=query.order_by(Complaint.created_at.desc()).all()
    if q: rows=[c for c in rows if q.lower() in (c.id+c.text+c.category+c.area).lower()]
    return [dto(c) for c in rows]

@app.get("/api/analytics/overview")
def overview(db: Session=Depends(db_session), _=Depends(current_user)):
    rows=db.query(Complaint).all(); n=len(rows)
    return {"total":n,"resolved":sum(c.status=="Resolved" for c in rows),"pending":sum(c.status=="Pending" for c in rows),"reopened":sum(c.status=="Reopened" for c in rows),"repeat_pct":round(100*sum(c.repeat for c in rows)/n) if n else 0,"departments":dict(Counter(c.department for c in rows)),"districts":dict(Counter(c.district for c in rows))}

@app.get("/api/insights")
def get_insights(db: Session=Depends(db_session), _=Depends(current_user)): return insights(db.query(Complaint).all())

@app.get("/api/actions")
def get_actions(db: Session=Depends(db_session), _=Depends(current_user)):
    return [{k:getattr(a,k) for k in ("id","title","district","department","owner","due_date","status","feedback")} for a in db.query(Action).order_by(Action.id.desc()).all()]

@app.post("/api/actions")
def create_action(body: ActionIn, db: Session=Depends(db_session), _=Depends(current_user)):
    a=Action(**body.model_dump()); db.add(a); db.flush(); audit(db, _, "action.created", str(a.id)); db.commit(); db.refresh(a); return {"id":a.id,"status":a.status}

@app.patch("/api/actions/{action_id}")
def update_action(action_id:int, status:str, feedback:str="", db:Session=Depends(db_session), _=Depends(current_user)):
    a=db.get(Action,action_id)
    if not a: raise HTTPException(404,"Action not found")
    a.status=status; a.feedback=feedback; audit(db, _, "action.updated", str(action_id)); db.commit(); return {"ok":True}

@app.get("/api/recommendation-decisions")
def get_decisions(db: Session=Depends(db_session), _=Depends(current_user)):
    return {x.key:x.decision for x in db.query(Decision).all()}

class DecisionIn(BaseModel): key: str; decision: str

@app.put("/api/recommendation-decisions")
def put_decision(body: DecisionIn, db: Session=Depends(db_session), _=Depends(current_user)):
    item=db.get(Decision, body.key) or Decision(key=body.key, decision=body.decision)
    item.decision=body.decision; db.add(item); audit(db, _, "recommendation.decision", body.key); db.commit()
    return {"ok":True}

@app.post("/api/demo/reset")
def reset_demo(db: Session=Depends(db_session), _=Depends(current_user)):
    db.query(Decision).delete(); db.query(Action).delete(); db.query(Complaint).delete(); db.commit()
    seed(db)
    audit(db, _, "demo.reset", "synthetic-dataset")
    db.commit()
    return {"ok":True,"data":"synthetic demo restored"}

@app.get("/api/audit")
def get_audit(db: Session=Depends(db_session), _=Depends(current_user)):
    return [{"id":x.id,"actor":x.actor,"event":x.event,"target":x.target,"created_at":x.created_at.isoformat()} for x in db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(200).all()]

@app.post("/api/complaints/import")
async def import_csv(file: UploadFile=File(...), db:Session=Depends(db_session), _=Depends(current_user)):
    raw=await file.read()
    try:
        if file.filename.lower().endswith(".csv"):
            rows=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        elif file.filename.lower().endswith((".xlsx", ".xls")):
            import pandas as pd
            rows=pd.read_excel(io.BytesIO(raw)).fillna("").to_dict(orient="records")
        else:
            raise HTTPException(400,"Upload a CSV or Excel file")
    except HTTPException: raise
    except Exception as exc: raise HTTPException(400,"Could not read dataset: "+str(exc))
    required={"complaint_id","district","department","category","status","text"}; inserted=0
    existing={x[0] for x in db.query(Complaint.id).all()}
    for row in rows:
        row={str(k).strip().lower(): str(v or "").strip() for k,v in row.items()}
        if not required.issubset(row): raise HTTPException(400,"Required columns: "+", ".join(sorted(required)))
        if not all(row.get(k) for k in required): raise HTTPException(400,"Required complaint fields cannot be empty")
        if row["status"] not in ("Pending","Resolved","Reopened"): raise HTTPException(400,"Status must be Pending, Resolved, or Reopened")
        if not row["complaint_id"] or row["complaint_id"] in existing: continue
        existing.add(row["complaint_id"])
        clean=re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\b(?:\+?\d[\d -]{8,}\d)\b","[REDACTED]",row["text"])
        date=row.get("created_at") or datetime.utcnow().date().isoformat()
        try: created=datetime.fromisoformat(date[:10])
        except ValueError: created=datetime.utcnow()
        db.add(Complaint(id=row["complaint_id"],created_at=created,district=row["district"],department=row["department"],category=row["category"],status=row["status"],repeat=row.get("repeat","false").lower() in ("true","1","yes"),area=row.get("area","Aggregated area"),text=clean,language=row.get("language","Unknown"),priority=row.get("priority","Medium"))); inserted+=1
    audit(db, _, "complaints.imported", str(inserted)); db.commit(); return {"inserted":inserted,"message":"Duplicates skipped; contact details redacted."}

@app.get("/health")
def health(): return {"status":"ok","data":"synthetic demo"}

# Serve the same-origin dashboard so the browser can safely use the authenticated API.
from pathlib import Path
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
@app.get("/", include_in_schema=False)
def home(): return FileResponse(FRONTEND / "index.html")
app.mount("/", StaticFiles(directory=FRONTEND), name="frontend")
