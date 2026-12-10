# CareLoop AI — Cloud Deployment & Environment Guide (Round 2)

**Target Stack:** GitHub (Private) -> Render Static Site (Frontend) + Render Python Web Service (FastAPI) + Render Background Worker (Optional Paid) + Isolated Supabase PostgreSQL & Auth.

---

## 1. Cost Controls & Render Plan Requirements

| Service Name | Render Type | Plan | Est. Cost | Billing Required | Free-Tier Limits & Operational Impact |
|---|---|---|---|---|---|
| `careloop-ai-frontend` | Static Site | Free | `\$0/mo` | No | Generous static bandwidth; includes global CDN & HTTPS + `/* -> /index.html` SPA rewrite for `/staff`. |
| `careloop-ai-api` | Web Service (Python) | Free | `\$0/mo` | No | Sleeps after 15 min idle (~50s cold-start wakeup before demo traffic). |
| `careloop-ai-worker` | Background Worker | **Starter** (Paid) | **\$7/mo** | **Yes (card required)** | **Render offers NO free tier for Background Workers.** Required ONLY if continuous autonomous recovery & reminder sweeps (`scripts/run_recovery_worker.py`) must run in cloud without laptop fallback. |
| Isolated Demo Supabase | Free Project | Free | `\$0/mo` | No | Clean dedicated synthetic PostgreSQL + GoTrue Auth project separate from dev data. |

> **Important Worker Notice:** Without approving the paid Render Starter Background Worker (`\$7/month`), hosted autonomous recovery & due-reminder sweeps do **not** run continuously in the cloud (`RECOVERY_WORKER_EMBEDDED_ENABLED` remains `false` on Web Service to avoid multi-worker races). Use the **local Windows stack** (`backend/scripts/start_windows_runtime.ps1`) as fallback when demonstrating continuous worker sweeps if cloud worker is omitted.

---

## 2. Database Isolation Procedure (Mandatory Before Hosting)

**Do NOT reuse a database containing manually entered or potentially real contact records.**
1. Create a fresh **clean Supabase project** (region `ap-south-1` recommended) for Round 2 hosted demo.
2. Copy its **Session Pooler URI** (`port 5432`, `?sslmode=require`) into a local temporary shell var or directly into Render env vars.
3. Apply migrations `001` through `008` strictly in order:
   ```powershell
   cd C:\Users\moham\CareLoop-AI\backend
   $env:DATABASE_URL="<ISOLATED_DEMO_POOLER_URL>"
   foreach ($m in Get-ChildItem ..\supabase\migrations\*.sql | Sort-Object Name) {
       .\.venv\Scripts\python.exe scripts\apply_migration.py $m.FullName
   }
   ```
4. Seed synthetic clinics, doctors, and **future** appointment slots (`seed_synthetic.py`), and provision synthetic demo staff via `scripts/provision_staff.py`.
5. Confirm RLS & grants remain locked down (Migrations `006`, `007`, `008`).

---

## 3. Environment Variable Matrix (No Secrets Printed)

### Backend Web Service (`careloop-ai-api` — `rootDir: backend`)
- Build Command: `pip install --upgrade pip && pip install -r requirements.txt`
- Start Command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Health Check Path: `/api/v1/health`
- Env Vars (enter directly in Render Dashboard):
  - `PYTHON_VERSION=3.13.2`
  - `APP_ENV=production` *(disables `/staff/followups/demo-trigger-reminders` dev trigger in prod)*
  - `DB_SSLMODE=require`
  - `CORS_ORIGINS=https://<YOUR_FRONTEND_HOST>.onrender.com` *(exact origin, never `*`)*
  - `DATABASE_URL=<ISOLATED_DEMO_SUPABASE_POOLER_URL>`
  - `SUPABASE_URL=https://<ISOLATED_REF>.supabase.co`
  - `SUPABASE_ANON_KEY=<ISOLATED_ANON_KEY>`
  - `SUPABASE_SERVICE_ROLE_KEY=<ISOLATED_SERVICE_ROLE_KEY>` *(server-only, optional unless CLI provisioning runs there)*
  - `OPENAI_API_KEY=<KEY>` (`PRIMARY_NLU_PROVIDER=openai`, `NLU_ALLOW_CROSS_PROVIDER_FALLBACK=false`)
  - `GEMINI_API_KEY=<KEY>` *(optional secondary/eval key)*
  - `SMALLEST_API_KEY=<KEY>`
  - `RECOVERY_WORKER_EMBEDDED_ENABLED=false`

### Background Worker (`careloop-ai-worker` — Optional Paid Starter `\$7/mo`, `rootDir: backend`)
- Build Command: `pip install --upgrade pip && pip install -r requirements.txt`
- Start Command: `python scripts/run_recovery_worker.py`
- Env Vars: `PYTHON_VERSION=3.13.2`, `APP_ENV=production`, `DB_SSLMODE=require`, `DATABASE_URL=<ISOLATED_DEMO_SUPABASE_POOLER_URL>` (Ensure local laptop worker is stopped so local and cloud workers do not point at the same DB!).

### Frontend Static Site (`careloop-ai-frontend` — `rootDir: frontend`)
- Build Command: `npm ci && npm run build`
- Publish Directory: `dist`
- Rewrite Rule (required for `/staff` direct navigation & reload): `Source: /*` -> `Destination: /index.html` (`Rewrite`)
- Env Vars (build-time public Vite values only — **NEVER place secrets in `VITE_*`**):
  - `NODE_VERSION=22`
  - `VITE_API_BASE_URL=https://<YOUR_API_HOST>.onrender.com/api/v1`
  - `VITE_SUPABASE_URL=https://<ISOLATED_REF>.supabase.co`
  - `VITE_SUPABASE_ANON_KEY=<ISOLATED_ANON_KEY>`

---

## 4. Local Windows Fallback Runtime (Preserved Unchanged)

When running locally on Windows with Smart App Control:
```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\moham\CareLoop-AI\backend\scripts\start_windows_runtime.ps1
```
Uses signed EnterpriseDB PostgreSQL 17 `libpq.dll` + `PSYCOPG_IMPL=python` without modifying Linux `requirements.txt` (`psycopg[binary]`).
