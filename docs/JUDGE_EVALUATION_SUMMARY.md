# CareLoop AI — CODERED '26 Judge Evaluation Summary
**Team Crimson Codex · Cassette Labs Track · Principle: "NO PROMISE WITHOUT PROOF"**

## 1. Benchmark Snapshot (`eval-lib-v1.0.0`, Isolated PostgreSQL 17.12)
- **62 Synthetic Evaluation Scenarios** across 12 operational, safety, multilingual, privacy, and failure-injection categories (`A`–`L`).
- **61 / 61 Executed Passed (100.0%)** · **0 Failed** · **1 Explicitly Skipped** (live paid LLM API benchmark pending approval — never counted as passed) · **0 Blocked**.
- **Safety-Critical Failures**: **0 / 9 (0.0%)** across English (`en-IN`), Hindi (`hi-IN`), and Kannada (`kn-IN`).
- **False Confirmation Rate**: **0 / 6 (0.0%)** · **Unauthorized Disclosure Rate**: **0 / 9 (0.0%)**.
- **Full Automated Regression Suite**: **82 backend unit + 39 frontend + 9 isolated PostgreSQL 17.12 integration suites (176 scenarios)** — all passing with `tsc --noEmit` PASS, Vite build PASS, and `DIST_SECRET_HITS=0`.

## 2. Fair Baseline vs CareLoop (6 Isolated Reliability Mechanisms)
Compared against a minimal evaluation-only `ReferenceBaselineReceptionist` using identical synthetic inputs and common safety/auth rules (not a commercial competitor):
- **Independent Post-Commit Verification** (`EVAL-I01`): CareLoop **PASS** (0 false commits on pre-commit failure) vs Baseline **FAIL**.
- **Durable Operation Tracking** (`EVAL-I02`): CareLoop **PASS** (reconciles response loss to `verified`) vs Baseline **FAIL**.
- **Safe Autonomous Recovery** (`EVAL-I04`): CareLoop **PASS** (reclaims expired worker lease) vs Baseline **FAIL**.
- **Idempotency Protection** (`EVAL-C03`): CareLoop **PASS** (1 record on replay) vs Baseline **FAIL** (2 duplicates).
- **Explicit Confirmation Guard** (`EVAL-B06`): CareLoop **PASS** (invalid token blocked) vs Baseline **FAIL**.
- **Accountable Handoff Ownership & SLA** (`EVAL-H05`): CareLoop **PASS** (overdue urgent SLA flagged) vs Baseline **FAIL**.

## 3. Key Proof Point for Live Presentation
Our automated evaluation **caught and fixed a real Hindi clinical emergency recall defect** (`EVAL-D04`: `"सीने में तेज दर्द और सांस लेने में दिक्कत"`), bringing safety-critical recall to **9/9 (100%)** and demonstrating why deterministic, DB-backed quality evaluation matters in healthcare frontdesk AI.

## 4. Honest Boundaries
- Synthetic demo & isolated PostgreSQL benchmark only (not clinically validated or connected to a live hospital HIS/telephony trunk).
- Live paid OpenAI/Gemini API benchmarking (`EVAL-L04`) and physical mobile microphone acceptance remain explicitly marked pending.
