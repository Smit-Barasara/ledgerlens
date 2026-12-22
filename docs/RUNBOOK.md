# LedgerLens Operations Runbook

## 1. Stuck queue / old `QUEUED` documents
- Check worker health: `docker compose logs --tail=100 worker beat`
- Check Redis connectivity: `docker compose exec redis redis-cli ping`
- Check queue depth: `docker compose exec redis redis-cli LLEN celery`
- Confirm beat is running `pipeline.sweep` every 60 seconds; trigger manually if needed:
  `docker compose exec api python -c "from app.pipeline.tasks import sweep_task; print(sweep_task())"`

## 2. Model API outage (Anthropic 429 / 5xx / timeout)
- Retryable errors automatically re-queue up to 3 attempts; check `failure_code` distribution in `/metrics/summary`.
- If outage persists, leave `EXTRACTOR=claude` so retryable failures stay `QUEUED` / `FAILED` for manual retry (`POST /documents/{id}/retry`) after recovery — do NOT switch production to `EXTRACTOR=fake`.
- Review daily budget cap in Redis (`GET budget:llm:YYYY-MM-DD`).

## 3. Full disk
- Inspect usage: `df -h` and `docker system df`.
- Prune unused Docker build caches/images: `docker system prune -af` (never remove named volumes `pgdata`!).
- Confirm 180-day S3 lifecycle rule and local retention task `pipeline.purge_expired` are active.

## 4. Database backup restore drill
1. List backups: `aws s3 ls s3://$S3_BUCKET/backups/`
2. Download backup: `aws s3 cp s3://$S3_BUCKET/backups/<file>.sql.gz /tmp/restore.sql.gz`
3. Restore into a clean scratch database first to verify integrity:
   `gunzip -c /tmp/restore.sql.gz | docker compose exec -T db psql -U postgres -d ledgerlens_restore_test`
4. Verify table row counts match expectations and RLS policies remain enabled (`\dp+`, `pg_policies`).

## 5. Secret rotation
1. Generate a new 32+ byte random `JWT_SECRET`.
2. Update `.env.prod` (never commit secrets), restart `api` and `worker` (existing access tokens expire within 15 min).
3. Rotate PostgreSQL role passwords (`ll_app`, `ll_system`, `ll_owner`) via `ALTER ROLE` and update `.env.prod`.
4. Rotate `ANTHROPIC_API_KEY` in the Anthropic Console and restart `worker`.
