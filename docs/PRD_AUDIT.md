# LedgerLens PRD Audit

Audit of implemented files and tests against [PRD.md](PRD.md) v2.0.
Status reflects code implemented on disk vs. runtime verification pending Docker / `uv` / `pnpm` outside this sandbox.

| PRD Section | Requirement | Status | Evidence |
|---|---|---|---|
| 2.2 | Roles (`admin`, `reviewer`, `viewer`), last admin protected | Met (unit/code) | `backend/app/auth/dependencies.py`, `backend/app/organisations/service.py`, `backend/tests/integration/test_auth_and_orgs.py` |
| 4 / 5 | Modular monolith (`api`, `worker`, `beat`), layer rules | Met | `backend/app/`, `docker-compose.yml` |
| 6.1 | Upload validation, magic bytes, dedup race, enqueue fallback | Met (unit/code) | `backend/app/documents/files.py`, `backend/app/documents/service.py`, `backend/tests/unit/test_storage_and_files.py` |
| 6.2 | 11-step pipeline, lease claim/renew, escalation, post-commit SSE | Met (code) | `backend/app/pipeline/orchestrator.py`, `backend/app/events/router.py`, `backend/tests/integration/test_pipeline_and_review.py` |
| 6.3 | Optimistic locking (`version`), `pg_advisory_xact_lock` on approve | Met (code) | `backend/app/review/service.py` |
| 6.4 | CSV/XLSX export, formula escaping, 5,000-row cap, audit row | Met (unit/code) | `backend/app/export/writers.py`, `backend/app/export/service.py`, `backend/tests/unit/test_export_writers.py` |
| 7 | State machine, retryable vs permanent, sweeper every minute | Met (unit/code) | `backend/app/documents/state.py`, `backend/app/pipeline/sweeper.py`, `backend/tests/unit/test_state_machine.py` |
| 8 | 12 tables, indexes, 3 DB roles, forced RLS, immutable audit | Met (code) | `backend/app/models/`, `backend/migrations/versions/0001_initial_schema.py`, `infra/postgres/init-roles.sql`, `backend/tests/integration/test_rls.py` |
| 9 | API v1 contracts, RFC 9457 Problem Details, cursor pagination | Met (code) | `backend/app/core/errors.py`, all routers mounted in `backend/app/main.py` |
| 10 | Extractor Protocol, Fake & Claude (`messages.parse`), prompts, budget Lua | Met (code) | `backend/app/pipeline/extractor.py`, `prompts/`, `budget.py`, `pricing.yaml` |
| 11 | Pure rules V0–V11 + GSTIN check character | Met (unit) | `backend/app/validation/`, `backend/tests/unit/test_gstin.py`, `test_validation_rules.py` |
| 12 | Auth, documents, review, exports, dashboard, admin screens | Met (code) | `frontend/src/features/` |
| 12 | PDF.js native renderer | Met | `frontend/src/components/PdfPreview.tsx` renders PDF pages with canvas, zoom, rotation, and page controls |
| 13 | Argon2id, lockout, rotating refresh, CSRF, rate limits, retention | Met (code) | `backend/app/core/security.py`, `ratelimit.py`, `pipeline/sweeper.py` |
| 14 | `.env.example`, prod safety guards, `Makefile` | Met | `.env.example`, `backend/app/core/config.py`, `Makefile` |
| 15 | JSON logs, Prometheus `/metrics`, Caddy/Compose prod, Terraform, Runbook | Met (files only) | `backend/app/core/telemetry.py`, `infra/`, `docs/RUNBOOK.md` |
| 15 | OpenTelemetry distributed trace export & live EC2 deploy/restore drill | Missing (runtime) | Not applied to AWS (requires user approval & cloud budget) |
| 16 | Synthetic generator, holdout split, scorer, regex baseline, k6 script | Met (unit/code) | `evals/`, `load/k6.js`, `backend/tests/unit/test_evals_scorer.py` |
| 16 | Playwright E2E test | Added (browser runtime pending) | `frontend/tests/e2e/auth-smoke.spec.ts`; Chromium launch needs a supported host/Ubuntu Playwright environment |
| 16 | 30 phone-photographed real synthetic invoices | Missing | Requires physical print/photos and manual holdout capture |
