# CareLoop AI — Official 24-Hour Hackathon Sprint Backlog

Prepared for the live 24-hour CODERED 2026 sprint after Round 2 judge feedback.

---

## P0 — Critical Reliability, Isolation & Core Workflow Fixes (Hours 0–8)

1. **Fix Staff Appointment `View` Detail Visibility ([KNOWN_ISSUES.md #6](./KNOWN_ISSUES.md))**: Replace inline below-table detail box with an accessible modal/drawer + auto-scroll focus on row click.
2. **Fix Bare 10-Digit Phone Normalization Under Family Contexts ([#1](./KNOWN_ISSUES.md))**: Ensure `expected_field == "phone"` works identically for caller and active family member across EN/HI/KN.
3. **Fix Compound-Sentence Name Stop-Word Stripping ([#2](./KNOWN_ISSUES.md))**: Remove connector fragments (`"and my"`, `"and her"`, `"for my"`) cleanly in `demographic_parser.py`.
4. **Fix Post-Booking `slot_already_booked` Stale State ([#4](./KNOWN_ISSUES.md))**: Automatically clear consumed `schedule_slot_id` and `booking_result` transitions when transitioning out of `BOOKED`.
5. **Root-Cause & Eliminate Intermittent Family Registration `HTTP 503` ([#5](./KNOWN_ISSUES.md))**: Add structured latency/exception logging and transient DB connection retry across family switches.
6. **Verify Security & Patient-Isolation Boundaries + Dual-Tab Handoff Continuation ([#8](./KNOWN_ISSUES.md))**: Verify end-to-end staff resolution <-> patient journey sync.

---

## P1 — End-to-End Lifecycle Acceptance, Voice & Benchmarks (Hours 8–16)

1. **Complete Manual Acceptance for Family Booking & Follow-Up Rebooking ([#10](./KNOWN_ISSUES.md))**: Human walkthrough across EN/HI/KN patient + staff journeys.
2. **Relationship-Aware Registration Prompts ([#7](./KNOWN_ISSUES.md))**: Tailor EN/HI/KN registration prompts to active relationship (`mother`, `father`, `child`, etc.).
3. **Safe Voice "Edit Details" Control During Confirmation ([#3](./KNOWN_ISSUES.md))**: Allow non-committing cancellation/edit trigger without weakening explicit click-only commit security.
4. **Physical Voice & Latency Optimization ([#11](./KNOWN_ISSUES.md))**: Calibrate physical laptop mic, Smallest.ai `lightning-v3.1` / `pulse`, and measure real acoustic turn latencies.
5. **Concurrent Booking & Recovery Worker Load Benchmarks**: Run multi-worker stress tests (`FOR UPDATE SKIP LOCKED`, duplicate-slot contention, and recovery throughput).

---

## P2 — Judge Feedback, Business Polish & Final Rehearsal (Hours 16–24)

1. **Judge Feedback & UI Polish ([#9](./KNOWN_ISSUES.md))**: Incorporate expert feedback and unify action-history markers for quick UI clicks.
2. **Business Model Validation & Scalability Evidence**: Refine clinic onboarding cost/ROI slide metrics based on measured DB/AI usage.
3. **Deployment Optimization**: Co-locate compute region near `aws-0-ap-south-1` and lock production build configuration.
4. **Reserved Final Regression & Presentation Rehearsal (Hours 20–24)**: Full automated suite freeze check + dry-run judging presentation (no risky code changes in final 2 hours).
