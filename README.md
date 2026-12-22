# LedgerLens

GST purchase-invoice processing for small Indian accounting teams.

**Principle:** the model reads, deterministic code checks, and a human decides. Nothing is approved automatically.

## Architecture

```mermaid
flowchart LR
  B[Browser: React] -->|HTTPS| C[Caddy]
  C -->|static files| B
  C -->|/api| A[FastAPI]
  A --> DB[(PostgreSQL + RLS)]
  A --> S[(Local / S3 Storage)]
  A -->|enqueue| R[(Redis)]
  R --> W[Celery worker]
  SC[Celery beat] --> R
  W --> DB
  W --> S
  W --> OCR[pdfplumber / PaddleOCR]
  W --> LLM[Claude API / Fake]
  W -->|publish status| R
  R -->|subscribe| A
  A -->|SSE| B
```

## Quick Start (Local Docker Compose)

Uses `EXTRACTOR=fake` and `EMAIL_BACKEND=console` by default — **no API key or cloud spend required**.

```powershell
# 1. Start PostgreSQL, Redis, FastAPI, Celery worker/beat, and Vite frontend
docker compose --env-file .env.example up --build -d

# 2. Run Alembic migrations as ll_owner
docker compose --env-file .env.example exec api alembic upgrade head

# 3. Seed demo organisation (admin@demo.local / LedgerLensDemoAdmin!1)
docker compose --env-file .env.example exec api python -m app.scripts.seed

# 4. Verify readiness
curl http://localhost:8000/api/v1/health/ready
```

Open `http://localhost:5173`.

For the same setup in one command, use `make setup`. Host ports can be changed with
`POSTGRES_PORT`, `REDIS_PORT`, `API_PORT`, and `FRONTEND_PORT` in `.env`.

## Demo Walkthrough

1. Sign in as `admin@demo.local` / `LedgerLensDemoAdmin!1` (or register a new org with valid GSTIN `27AAPFU0939F1ZV`).
2. Upload a PDF/JPG/PNG invoice on `/documents` (up to 10 MB, 5 pages). Status updates arrive live via SSE.
3. Click the document to open `/documents/:id` — inspect side-by-side preview, field flags, and V0–V11 validation issues.
4. Edit a field and press `Ctrl+S` (re-runs all rules with optimistic locking).
5. Approve (or override with 10+ char reason if errors remain) or reject with a reason.
6. Export approved invoices as CSV or XLSX on `/exports`.
7. View metrics on `/dashboard` and immutable changes on `/admin/audit`.

## Testing & Verification

```powershell
# Backend (inside Docker or local uv env pinned to Python 3.12)
cd backend
uv sync --dev
uv run ruff check .
uv run ruff format --check .
uv run mypy app
uv run pytest

# Frontend
cd frontend
pnpm install
pnpm lint
pnpm typecheck
pnpm build
pnpm generate:api

# Synthetic evaluation (regex baseline — free)
python -m evals.run --mode regex

# Load test (requires k6)
k6 run load/k6.js
```

## Evaluation Note & Known Limitations

- **No accuracy numbers are claimed yet** — run `python -m evals.run --mode regex` locally to generate your baseline report in `evals/reports/`. Paid Claude runs require explicit `--allow-paid` and an `ANTHROPIC_API_KEY`.
- Synthetic invoice results do **not** prove real-world accuracy.
- Single-EC2 production topology (`infra/terraform/`) is a single point of failure (documented intentionally for portfolio cost control).
- See [docs/PRD_AUDIT.md](docs/PRD_AUDIT.md) for the complete requirement-by-requirement checklist, [docs/DECISIONS.md](docs/DECISIONS.md) for architecture decisions, and [docs/RUNBOOK.md](docs/RUNBOOK.md) for operations procedures.
