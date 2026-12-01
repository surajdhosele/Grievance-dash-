from datetime import datetime
from .models import Complaint, Action

SAMPLE = [
 ("MP181-1001","2026-10-02","Bhopal","Water Supply","Irregular supply","Pending",True,"Zone 10","पिछले दस दिनों से नल में पानी नहीं आ रहा है।","Hindi","High"),
 ("MP181-1002","2026-10-03","Bhopal","Water Supply","Irregular supply","Resolved",True,"Zone 10","No water supply for several days in our locality.","English","High"),
 ("MP181-1003","2026-10-05","Bhopal","Water Supply","Low pressure","Pending",True,"Zone 10","पानी का दबाव बहुत कम है और समय भी तय नहीं है।","Hindi","Medium"),
 ("MP181-1004","2026-10-08","Indore","Electricity","Power outage","Resolved",False,"Zone 4","Frequent power cuts in the evening.","English","Medium"),
 ("MP181-1005","2026-10-11","Jabalpur","Health","Medicine availability","Pending",False,"Central Ward","अस्पताल में जरूरी दवाइयां उपलब्ध नहीं हैं।","Hindi","High"),
 ("MP181-1006","2026-10-13","Gwalior","Public Works","Road damage","Pending",True,"Lashkar","Large potholes on the main road have not been repaired.","English","Medium"),
 ("MP181-1007","2026-10-16","Ujjain","Education","Teacher absence","Resolved",False,"North Ward","स्कूल में शिक्षक नियमित रूप से नहीं आते हैं।","Hindi","Medium"),
 ("MP181-1008","2026-10-20","Bhopal","Water Supply","Irregular supply","Reopened",True,"Zone 10","जल आपूर्ति पिछले सप्ताह से फिर बंद है।","Hindi","High"),
 ("MP181-1009","2026-10-23","Indore","Water Supply","Leakage","Pending",False,"Zone 2","पाइप लाइन से लगातार पानी बह रहा है।","Hindi","Low"),
 ("MP181-1010","2026-10-27","Gwalior","Electricity","Transformer fault","Pending",True,"Thatipur","Transformer trips several times every day.","English","High"),
 ("MP181-1011","2026-11-01","Bhopal","Water Supply","Irregular supply","Pending",True,"Zone 10","Water comes only for a few minutes each morning.","English","High"),
 ("MP181-1012","2026-11-04","Jabalpur","Public Works","Road damage","Resolved",False,"Civil Lines","सड़क पर गहरे गड्ढे हैं और दुर्घटना का खतरा है।","Hindi","High"),
]

def seed(session):
    if not session.query(Complaint).count():
        for r in SAMPLE:
            session.add(Complaint(id=r[0], created_at=datetime.fromisoformat(r[1]), district=r[2], department=r[3], category=r[4], status=r[5], repeat=r[6], area=r[7], text=r[8], language=r[9], priority=r[10]))
        session.commit()
    if session.query(Action).count() == 0:
        session.add_all([
            Action(title="Inspect Zone 10 supply schedule and pipeline pressure", district="Bhopal", department="Water Supply", owner="District Water Officer", due_date="2026-12-12", status="In progress"),
            Action(title="Assess repeat transformer faults in Thatipur", district="Gwalior", department="Electricity", owner="Grid Maintenance Team", due_date="2026-12-15", status="Planned"),
            Action(title="Verify recurring road repair quality in Lashkar", district="Gwalior", department="Public Works", owner="Ward Engineer", due_date="2026-12-18", status="Planned"),
        ])
        session.commit()
