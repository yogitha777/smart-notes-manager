# Personal Smart Notes Manager

A full-stack multi-user web application for organizing academic notes by subject and date, uploading images and PDFs into private cloud storage, manually generating consolidated subject-wise PDFs, and optionally sharing notes with other registered users.

## Tech Stack

- **Frontend:** React, Vite, JavaScript, Tailwind CSS, React Router
- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy, PostgreSQL (`psycopg`)
- **Database & Storage:** Supabase PostgreSQL & Supabase Private Storage
- **Auth & Security:** Argon2 (`argon2-cffi`), JWT (`PyJWT`), backend ownership & share authorization
- **PDF Processing:** PyMuPDF (`fitz`), `pypdf`, `Pillow`

---

## Project Structure

```text
.
├── backend/
│   ├── app/
│   │   ├── core/        # Config, DB, security, storage helpers
│   │   ├── models/      # SQLAlchemy ORM models
│   │   ├── schemas/     # Pydantic schemas
│   │   ├── services/    # Business logic & PDF processing
│   │   ├── routes/      # FastAPI REST routers
│   │   └── main.py      # Application entrypoint
│   ├── tests/           # Automated backend tests
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── api/         # REST API client
│   │   ├── components/  # Reusable UI components
│   │   ├── context/     # Auth & app state providers
│   │   ├── pages/       # Route views
│   │   └── App.jsx
│   ├── package.json
│   └── .env.example
├── DEVELOPMENT.md
└── README.md
```

---

## Manual Setup Instructions (Supabase & Environment Variables)

### 1. Create a Supabase Project
1. Sign in to [Supabase](https://supabase.com/) and create a new project.
2. **Database URL:** Go to **Project Settings → Database → Connection string (URI)**. Use Supabase's IPv4-compatible **Session Pooler on port `5432`** (or direct PostgreSQL URI) formatted for SQLAlchemy with psycopg v3:
   ```text
   postgresql+psycopg://postgres.<YOUR_PROJECT_REF>:<YOUR_DB_PASSWORD>@aws-0-<REGION>.pooler.supabase.com:5432/postgres?sslmode=require
   ```
   *(Do **not** use the Transaction Pooler on port `6543`: session-level timeouts, `DB_PREPARE_THRESHOLD=`, and PostgreSQL advisory locks require Session Pooler on port `5432` or a direct connection.)*
3. **API URL & Service Role Key:** Go to **Project Settings → API** and copy:
   - **Project URL** -> `SUPABASE_URL`
   - **service_role secret key** -> `SUPABASE_SERVICE_ROLE_KEY` *(Keep this strictly in `backend/.env`; never expose it in `frontend/`.)*
4. **Private Storage Bucket:** Go to **Storage → New bucket**:
   - Name: `notes-private` (or your preferred name, matching `SUPABASE_STORAGE_BUCKET`).
   - Keep **Public bucket** **UNCHECKED** (private bucket).

### 2. Configure Backend Environment
```powershell
cd backend
copy .env.example .env
```
Edit `backend/.env` and fill in:
- `ENVIRONMENT` (`development` locally; `production` when deployed) and `DEBUG` (`false` in production)
- `FRONTEND_ORIGIN` (in production, comma-separated `https://` origin(s) with no wildcards or localhost)
- `DATABASE_URL` (Supabase Session Pooler port `5432`) and optional `DB_POOL_*` / timeout settings (`DB_PREPARE_THRESHOLD=` empty to disable client prepared statements for PgBouncer compatibility)
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`
- `SUPABASE_STORAGE_BUCKET`
- `JWT_SECRET_KEY` (generate a strong random string, e.g., `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
- Optional SMTP settings (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS`, `SMTP_TIMEOUT_SECONDS`) for password reset emails in production.
- Proxy / rate-limit settings (`RATE_LIMIT_ENABLED`, `TRUST_PROXY_HEADERS`, `TRUSTED_PROXY_COUNT`) and upload/PDF limits (`MAX_UPLOAD_SIZE_MB`, `MAX_FILES_PER_UPLOAD`, `MAX_BATCH_UPLOAD_SIZE_MB`, `MAX_IMAGE_PIXELS`, `MAX_GENERATED_PDF_PAGES`, `MAX_GENERATED_PDF_SIZE_MB`).

### 3. Configure Frontend Environment
```powershell
cd frontend
copy .env.example .env
```
Default `VITE_API_BASE_URL=http://127.0.0.1:8000` works out of the box for local development. For production builds (e.g., Vercel), `VITE_API_BASE_URL` is **required** and must be set to your backend's absolute `https://` origin URL (with SPA rewrites configured via [frontend/vercel.json](frontend/vercel.json)).

---

## Running Locally

### Backend (FastAPI)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```
> **Deployment Order Note:** Always run `alembic upgrade head` (using Supabase Session Pooler on port `5432`) **before** starting the backend. Auth and user-search rate limiting depends on `rate_limit_buckets` and fails closed with HTTP `503` if migrations have not been applied. Behind a reverse proxy in production (e.g., Render), set `TRUST_PROXY_HEADERS=true` and `TRUSTED_PROXY_COUNT=1` (or the exact number of trusted proxy hops appending to `X-Forwarded-For`).
Run backend automated tests:
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests -v
```
Health check: `http://127.0.0.1:8000/api/health`
Interactive API docs (when `DEBUG=true`): `http://127.0.0.1:8000/docs`

### Frontend (React + Vite)
```powershell
cd frontend
npm install
npm run dev
```
Open the URL printed by Vite (typically `http://localhost:5173`).
