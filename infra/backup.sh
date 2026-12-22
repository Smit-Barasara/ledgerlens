#!/usr/bin/env bash
set -euo pipefail

# Daily PostgreSQL backup to S3 (14-day lifecycle configured on bucket prefix backups/).
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="/tmp/ledgerlens_${TIMESTAMP}.sql.gz"
S3_BUCKET="${S3_BUCKET:?S3_BUCKET must be set}"

docker compose -f /opt/ledgerlens/infra/compose.prod.yml exec -T db \
  pg_dump -U postgres -d ledgerlens | gzip > "${BACKUP_FILE}"

aws s3 cp "${BACKUP_FILE}" "s3://${S3_BUCKET}/backups/ledgerlens_${TIMESTAMP}.sql.gz" --sse AES256
rm -f "${BACKUP_FILE}"
echo "Backup uploaded: s3://${S3_BUCKET}/backups/ledgerlens_${TIMESTAMP}.sql.gz"
