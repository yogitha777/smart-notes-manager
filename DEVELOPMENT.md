# DEVELOPMENT.md — Personal Smart Notes Manager

This file tracks module progress, architectural decisions, pending tasks, and known issues throughout development.

---

## Project Status Overview

| Phase | Module | Status | Notes |
| --- | --- | --- | --- |
| 1 | Project Scaffolding & Environment Setup | **Completed** | Directory structure, `.env.example`, `README.md`, FastAPI `/api/health`, Vite + React + Tailwind v4 shell verified |
| 2 | Database & Authentication | **Completed** | All 6 SQLAlchemy models, Alembic initial migration (`1ff504ef7564`), Argon2id + JWT (`token_version`), Forgot/Reset Password, Settings/Change Password, Frontend Auth & Sidebar Shell, 13 pytest tests passing |
| 3 | Dashboard & Subject Management | **Completed** | Subject CRUD (`/api/subjects`), Dashboard summary (`/api/dashboard`), case-insensitive duplicate prevention, ownership isolation, sorting/search, React Dashboard/Subjects/Detail pages |
| 4 | Notes Upload & Private Storage | **Completed** | Private Supabase/local storage service, magic-byte & Pillow/pypdf validation, UUID storage paths, multi-file batch results, SHA-256 duplicate warnings, authorized preview/download, storage-first delete & compensating cleanup |
| 5 | Consolidated PDF Generation | **Completed** | Manual `Generate / Update PDF`, PyMuPDF + pypdf + Pillow consolidation, portrait/landscape A4 preservation, SHA-256 duplicate exclusion, chronological ordering, safe replacement preserving previous PDF on failure, Subject Detail & My PDFs UI |
| 6 | Optional Note Sharing | **Completed** | Email user lookup (`/api/users/search`), subject/file/PDF sharing & revocation (`/api/shares`), read/preview/download permission inheritance, `ShareModal`, `SharedWithMePage`, read-only shared subject view |
| 7 | End-to-End Testing & Polish | **Verified (Awaiting Sign-off)** | Security audit, `StorageError` 503 handler, CORS origin normalization, shared-PDF regeneration policy verified, 40/40 pytest tests & Vite build passing |

---

## Key Architectural Decisions

1. **Separated Frontend & Backend (`frontend/` + `backend/`)**
   - React + Vite + Tailwind CSS + React Router communicate with a FastAPI REST API (`/api/...`).
   - All Supabase credentials (`DATABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`) and `JWT_SECRET_KEY` live exclusively in `backend/.env` and are never exposed to the frontend.

2. **Database Driver & ORM**
   - Using **SQLAlchemy 2.x** with **psycopg v3 (`psycopg[binary]`)** for PostgreSQL on Supabase (`postgresql+psycopg://...`).
   - Normalized schema planned for Phase 2+: `users`, `password_reset_tokens`, `subjects`, `uploaded_files`, `generated_pdfs`, `shares`.

3. **Authentication & Password Reset (Confirmed)**
   - **Argon2** (`argon2-cffi`) for password hashing.
   - **JWT** (`PyJWT`) for stateless API authentication; backend derives user identity solely from the verified JWT.
   - **Forgot Password**: Random, time-limited, single-use reset tokens stored as SHA-256 hashes in the database. Supports optional SMTP delivery; in local `DEBUG=true` mode, reset links are logged/surfaced safely for development testing. Users can also change passwords in **Settings**.

4. **Private Storage & Duplicate Handling (Confirmed)**
   - **Supabase Storage private bucket**: All original uploads and consolidated PDFs are stored privately and accessed only via backend-authorized endpoints.
   - **Duplicate uploads**: Allowed with a non-blocking warning using per-subject SHA-256 checksum comparison. Original files are never altered; during consolidated PDF generation, identical duplicates (by SHA-256) are skipped so content is not included twice.

5. **Consolidated PDF Strategy**
   - Manual regeneration only (`Generate / Update PDF` button). Never triggered automatically on upload, and never appended onto old generated PDFs (rebuilt cleanly from current eligible source files).

6. **Shared Consolidated PDF Regeneration Policy**
   - Because there is one living `GeneratedPDF` per subject (`generated_pdfs.id` is preserved across regenerations), an active individual `pdf` share intentionally grants the recipient continued read access to the updated consolidated PDF unless the owner revokes access (without exposing source files or the parent subject).

---

## Pending Tasks (Pre-Production Sign-off)
- Complete manual two-account browser verification checklist.
- Populate live Supabase credentials in `backend/.env` and apply `alembic upgrade head` against Supabase PostgreSQL before starting or deploying the backend.

---

## Production Deployment & Security Conventions
- **Migration-Before-Startup Ordering (Mandatory):** Always run `alembic upgrade head` (via Supabase Session Pooler port `5432`, never Transaction Pooler `6543`) **before** starting or reloading the FastAPI backend. Rate limiting uses the `rate_limit_buckets` table and intentionally fails closed (`503 Service Unavailable`) if the table is missing or the database is unreachable.
- **Future Alembic Migrations (Mandatory RLS Convention):** Because Supabase exposes `public` tables to PostgREST roles unless locked down, every future migration creating a new table in `public` **must** execute `ALTER TABLE public.<table_name> ENABLE ROW LEVEL SECURITY;` (without `FORCE`, so the backend's `postgres` owner role continues bypassing RLS while `anon`/`authenticated` remain denied). See `backend/alembic/script.py.mako`.
- **Trusted Proxy Assumptions (`TRUST_PROXY_HEADERS` & `TRUSTED_PROXY_COUNT`):**
  - Keep `TRUST_PROXY_HEADERS=false` locally or whenever the backend is directly reachable without a reverse proxy so `X-Forwarded-For` / `X-Real-IP` cannot be spoofed.
  - When deployed behind a trusted edge proxy that appends the connecting peer IP to `X-Forwarded-For` (e.g., Render with 1 hop: `TRUST_PROXY_HEADERS=true`, `TRUSTED_PROXY_COUNT=1`; Cloudflare + Render with 2 hops: `TRUSTED_PROXY_COUNT=2`), the rate limiter selects from the right side of the `X-Forwarded-For` chain (`ips[-TRUSTED_PROXY_COUNT]`) so client-prepended headers cannot bypass IP rate limits. Ensure the backend origin is not publicly reachable bypassing the proxy.

---

## Known Issues & Environment Notes
- Python `3.14.2` and Node `v24.19.0` detected in local environment.
- When `DATABASE_URL` is empty and `ENVIRONMENT=development`, backend falls back to `sqlite:///./smart_notes_local.db` so Phase 2 auth & migrations can be tested prior to connecting Supabase PostgreSQL.
- `dev_reset_link` is returned by `/api/auth/forgot-password` **only** when `DEBUG=true`, `ENVIRONMENT=development`, and `SMTP_HOST` is empty; in production (`DEBUG=false` or `ENVIRONMENT != development`), it is omitted and reset links are never logged.
- Phase 2 review hardening: `Settings` enforces strong `JWT_SECRET_KEY` (>= 32 chars, non-placeholder) outside `development`, restricts `JWT_ALGORITHM` to `HS256`/`HS384`/`HS512`, and normalizes `postgres://`/`postgresql://` URLs to `postgresql+psycopg://`. Frontend clears stale sessions on `401` and syncs logout across tabs.
