# Architecture & Build Decisions

Decisions made while implementing [PRD.md](PRD.md).

## D-001: Pin Python 3.12 (`>=3.12,<3.14`)
- **Date:** 2026-12-21
- **Context:** Local host has Python 3.14.7, but `paddlepaddle` binary wheels currently cap at Python 3.13 (no `cp314` wheels).
- **Decision:** Pin Python 3.12 in `backend/.python-version`, `backend/pyproject.toml`, and `backend/Dockerfile`. Use `uv` to manage the virtual environment.

## D-002: `COOKIE_SECURE` setting for local HTTP development
- **Date:** 2026-12-21
- **Context:** Section 13 mandates `HttpOnly; Secure; SameSite=Lax` cookies, while local dev runs on `http://localhost:5173`. Some HTTP clients and browsers reject `Secure` cookies over plain HTTP.
- **Decision:** Expose `COOKIE_SECURE` (default `true`). `.env.example` sets `false` for `APP_ENV=local`, and startup refuses `COOKIE_SECURE=false` when `APP_ENV=production`. In dev, Vite proxies `/api` to `http://api:8000` so cookies stay same-origin.

## D-003: Non-unique `organisations.gstin`
- **Date:** 2026-12-21
- **Context:** The PRD does not specify whether two organisations may register the same GSTIN (e.g., separate branches/teams or test accounts).
- **Decision:** Do not place a unique constraint on `organisations.gstin`. GSTIN must still pass V1 format/state/checksum validation.

## D-004: Row-Level Security on `organisations`, `refresh_tokens`, and `password_resets`
- **Date:** 2026-12-21
- **Context:** Section 8 mandates forced RLS on every table with `org_id` except `users` and `invites`. `organisations` uses `id` rather than `org_id`, and `refresh_tokens` / `password_resets` reference `user_id` without `org_id`.
- **Decision:**
  - Enable and force RLS on `organisations` keyed on `id = NULLIF(current_setting('app.org_id', true), '')::uuid`. During registration, pre-generate `org_id` and run `set_config('app.org_id', org_id, true)` before inserting the organisation.
  - Keep `users`, `invites`, `refresh_tokens`, and `password_resets` outside RLS because auth flows must look them up by email/token before a tenant is known. Their repositories filter explicitly and are covered by integration tests.
  - Hook SQLAlchemy transaction `after_begin` to re-apply `app.org_id` from a `ContextVar`, so `set_config(..., is_local=true)` survives multi-transaction sessions.

## D-005: Account lockout error code
- **Date:** 2026-12-21
- **Context:** Section 13 specifies a 15-minute lockout after 5 failed logins, without specifying the HTTP error code.
- **Decision:** Return `401 INVALID_CREDENTIALS` (same response as wrong password) to avoid leaking account existence or lockout state.

## D-006: Generated OpenAPI client with `openapi-typescript` + `openapi-fetch`
- **Date:** 2026-12-21
- **Context:** Section 12 requires a generated API client without naming the tool.
- **Decision:** Use `openapi-typescript` to generate strict types from FastAPI's `/openapi.json` into `frontend/src/api/schema.d.ts`, paired with `openapi-fetch`.

## D-007: Production startup guards
- **Date:** 2026-12-21
- **Context:** Section 14 requires refusing default secrets and `EXTRACTOR=fake` in production.
- **Decision:** When `APP_ENV=production`, also refuse `JWT_SECRET` shorter than 32 bytes, `EMAIL_BACKEND=console`, `STORAGE_BACKEND=local`, and `COOKIE_SECURE=false`.

## D-008: Console email backend PII hygiene
- **Date:** 2026-12-21
- **Context:** Section 13 forbids emails in logs; Section 14 uses `EMAIL_BACKEND=console` locally for invite/reset links.
- **Decision:** The console email adapter is local-only and prints the action URL/token without logging recipient email addresses or names.

## D-009: Validation & state-machine clarifications (for Prompts 2 & 3)
- Budget blocks (`blocked_reason=BUDGET`) will not increment `attempts`, and the sweeper will enqueue them immediately after clearing the block on UTC day rollover.
- `V2` invoice number regex checks the trimmed printed value (spaces fail per CGST Rule 46).
- `V11` treats `taxable_value` as post-discount.
- Only monetary amounts are rounded half-up to 2 decimal places; `quantity` and `unit_rate` keep up to 3 decimal places.
- `pg_advisory_xact_lock` key will be the first 8 bytes of SHA-256 over the normalised tuple as a signed `int64`.
- Local file serving will use an authenticated/HMAC-signed API route `GET /api/v1/documents/{id}/file/content`.

## D-010: Native PDF preview
- **Decision:** Render PDF documents with `pdfjs-dist` canvas in the review workspace instead of an iframe.
- **Why:** Canvas rendering supports controlled zoom and rotation, page navigation, and a consistent desktop workspace.

## D-011: Committed dependency lockfiles
- **Decision:** Commit `backend/uv.lock` and `frontend/pnpm-lock.yaml`.
- **Why:** The PRD requires reproducible builds; Docker and CI now install from lockfiles rather than unconstrained resolution.

## D-012: Docker Compose host-port isolation
- **Decision:** Database, Redis, API, and frontend host ports are configurable in `.env.example`.
- **Why:** Shared development machines may already use the default ports. Container-to-container ports remain unchanged.

## D-013: E2E browser verification boundary
- **Decision:** Keep a Playwright smoke test in the repository, but do not claim a pass when Chromium cannot launch in the local unsupported Alpine container.
- **Why:** Browser dependencies and the live stack are runtime requirements; test code is retained for CI or a supported Ubuntu host.

## D-014: Integration-test infrastructure isolation
- **Date:** 2026-12-22
- **Context:** CI integration tests need database cleanup privileges, valid email addresses, and predictable rate-limit behavior across unrelated auth-flow tests.
- **Decision:** Truncate test tables using the schema-owner connection, use deliverable email domains in fixtures, and override the app's rate limiter with `NoopRateLimiter` in the shared integration client. Keep rate-limit behavior covered by focused tests.
- **Why:** The test harness should not require production roles or external email-domain exceptions, and incidental rate limits should not make functional integration tests order-dependent.
