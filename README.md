# JANSEVA AI — Smart Grievance Analytics & Prevention System

A hackathon MVP for exploring synthetic Madhya Pradesh grievance records, spotting recurring service patterns, and tracking preventive actions. All included records and AI insights are simulated; this app has no connection to CM Helpline 181 systems.

## Run locally

The dashboard is served by FastAPI and reads/writes the database through same-origin API calls. It opens directly to the overview; a short-lived demo session is initialized automatically for loopback requests in development. Complaint filters, overview metrics, patterns, action tracking, officer decisions, CSV/Excel import, and CSV/PDF-print reports use SQLite. PostgreSQL is supported by setting `DATABASE_URL` and installing the listed driver.

## GitHub Pages deployment

The repository includes `.github/workflows/pages.yml`. On Pages, the static frontend runs in demo mode: the synthetic records and interactive features work in the browser, while imported CSV data, action changes, and officer decisions persist in that browser's `localStorage`. CSV import and CSV/PDF-print exports are supported. GitHub Pages does not run the FastAPI API or PostgreSQL, so Excel upload and shared server persistence remain available only when using the backend.

To publish, open the repository's **Settings → Pages**, select **GitHub Actions** as the build and deployment source, and save. Then push to `main` (or run **Deploy JANSEVA AI to GitHub Pages** from the Actions tab). The workflow deploys the static `frontend` directory automatically. The repository site URL is `https://surajdhosele.github.io/Grievance-dash-/`.

### Windows quick start

Install Python 3.10+ (enable **Add Python to PATH**), then double-click `Start JANSEVA AI.bat`. The launcher creates a virtual environment, installs dependencies, opens the app, and starts the server. Keep its terminal window open while presenting. Open `http://127.0.0.1:8000` if the browser does not open automatically.

### Manual start (Python 3.10+)

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

API docs: `http://127.0.0.1:8000/docs`. The MVP API uses SQLite by default for zero-setup demonstration. Production mode requires an explicit non-SQLite `DATABASE_URL`; automatic demo sessions and the development login endpoint are disabled there until a managed identity provider is integrated. For local manual API login, set `JANSEVA_DEMO_EMAIL` and `JANSEVA_DEMO_PASSWORD`; no credentials are embedded in frontend files. See `backend/.env.example` for configuration names. Configure exact trusted origins with `JANSEVA_CORS_ORIGINS` only if the frontend and API are on separate origins.

## Security and test checks

The API uses short-lived bearer sessions, denies wildcard CORS, sets browser security headers, validates action and decision fields, and limits dataset uploads to 5 MB and 5,000 records. CSV imports redact email/phone patterns before storage. Downloaded CSV cells that could be interpreted as spreadsheet formulas are escaped. These controls make the hackathon demo safer to review; they are not a production identity, audit, or citizen-data security program. Do not deploy real grievance data without managed identity, rate limiting at the edge, database access controls, retention policies, and an operational security review.

Install `backend/requirements-dev.txt` and run `python -m pytest -q` from the repository root. Run frontend security tests with `node --test tests/frontend-security.test.cjs`. GitHub Actions runs the API/accessibility tests, JavaScript tests, dependency audit, and Bandit scan on pushes and pull requests.

## Architecture

```text
  Browser UI (vanilla JavaScript, responsive)
  ├─ Overview, complaint explorer, pattern insights, action tracker, data import, reports
  ├─ GitHub Pages: synthetic demo records, browser storage, static CSV import
  └─ Local FastAPI REST API (same-origin, bearer-authenticated)
       ├─ Demo API authentication (dashboard session initialized automatically)
       ├─ Complaint, insight, action and report endpoints
       ├─ Pandas ingest/validation + PII redaction
       ├─ Explainable grouped-pattern summaries with keyword evidence and unverified cause hypotheses
       └─ SQLAlchemy models → SQLite demo / PostgreSQL production
```

Pattern outputs group records by district, department, and category with keyword evidence. The current pattern engine is a transparent heuristic baseline; it does not use a trained classifier or semantic clustering. Possible causes are hypotheses, never verified findings. A human officer must investigate and verify before acting.

## Project structure

```text
frontend/index.html       Browser MVP
frontend/config.js        Local API / static demo mode switch
frontend/styles.css       Responsive dashboard styles
frontend/accessibility.css Keyboard focus, contrast and reduced motion support
frontend/security.js      Escaping, CSV validation, PII redaction and safe export helpers
frontend/print.css        Print-to-PDF styles
frontend/app.js           API-backed dashboard, filters, actions, imports and exports
backend/app/main.py       FastAPI routes and demo auth
backend/app/models.py     SQLAlchemy schema
backend/app/analysis.py   Explainable recurring-pattern analysis
backend/app/seed.py       Synthetic sample data
backend/requirements.txt  Backend dependencies
backend/.env.example      Configuration template
data/sample_grievances.csv Synthetic bilingual example records
.github/workflows/pages.yml GitHub Pages deployment workflow
```

## API overview

`POST /api/auth/login`; `GET /api/complaints`; `POST /api/complaints/import`; `GET /api/analytics/overview`; `GET /api/insights`; `POST /api/actions`; `GET /api/actions`; `PATCH /api/actions/{id}`; `GET/PUT /api/recommendation-decisions`. OpenAPI documentation is served at `/docs`.

## Data and privacy

Sample rows are fabricated. The frontend masks names/contact fields in display, and the API import redacts phone numbers and email addresses. Do not upload real citizen data into this demo. Production requires managed identity, HTTPS, secure secret storage, database migrations, retention controls, audit review, and access policies approved by the data owner.
