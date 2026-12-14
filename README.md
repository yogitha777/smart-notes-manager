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
2. **Database URL:** Go to **Project Settings → Database → Connection string (URI)**. Copy the PostgreSQL URI and format it for SQLAlchemy with psycopg v3:
   ```text
   postgresql+psycopg://postgres:<YOUR_DB_PASSWORD>@db.<YOUR_PROJECT_REF>.supabase.co:5432/postgres?sslmode=require
   ```
   *(If using Supabase's Connection Pooler on port `6543`, use the pooler host and user format shown in your Supabase dashboard.)*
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
- `DATABASE_URL`
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`
- `SUPABASE_STORAGE_BUCKET`
- `JWT_SECRET_KEY` (generate a strong random string, e.g., `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
- Optional SMTP settings (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`) for password reset emails in production.

### 3. Configure Frontend Environment
```powershell
cd frontend
copy .env.example .env
```
Default `VITE_API_BASE_URL=http://127.0.0.1:8000` works out of the box for local development.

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
