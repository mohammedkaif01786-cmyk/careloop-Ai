# CareLoop AI — Round 2 Release Security & Privacy Checklist

Verified on branch `release/codered-round2`:

- [x] **No Tracked `.env` or Credential Files**: `git ls-files` contains `0` `.env`, `.log`, `.png`, `.dump`, or `.sqlite*` files (`TRACKED_DOTENV=[]`).
- [x] **Git Commit History Secret Audit**: Scanned all commits on `git log --all -p` for OpenAI (`sk-`), Gemini (`AIzaSy`), Supabase service-role (`sb_secret_`, `sbp_`), PostgreSQL URLs with credentials, and JWT bearer tokens (`eyJhbGciOiJ...`). Zero real credentials found (only explicit placeholder/fake test strings in unit tests and `.env.example`).
- [x] **Email / Contact PII Audit**: Scanned 171 tracked source/doc/test files; zero non-synthetic/real personal email addresses found.
- [x] **Production JS Bundle Secret Scan**: Built `frontend/dist/assets/*.js` and confirmed zero backend secrets (`SERVICE_ROLE`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `SMALLEST_API_KEY`, `postgresql://`, `sb_secret_`) exist in browser bundles (`DIST_SECRET_CLEAN=OK`).
- [x] **VITE_* Exposure Audit**: Only public `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY` exist in `.env.example` / `render.yaml`.
- [x] **CORS & Host Validation**: FastAPI uses explicit `CORS_ORIGINS` (`allow_credentials=True`, never wildcard `*`); hosted `frontend/src/api/client.ts` never defaults to `127.0.0.1` on non-localhost origins.
- [x] **Supabase RLS & Data API Lockdown**: Verified `rowsecurity = true` on all public schema tables (`001`–`008`) and zero privileged Data API table grants to `anon` or `authenticated`.
- [x] **Production Demo-Trigger Guard**: `reminder_worker.py` rejects `POST /staff/followups/demo-trigger-reminders` with `HTTP 403` when `APP_ENV=production`.
- [x] **Database Isolation Requirement Documented**: Hosted deployment strictly requires a fresh clean Supabase demo project (`DEPLOYMENT_GUIDE.md`) rather than exposing development DB contact entries.
