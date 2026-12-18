#!/bin/sh
set -e

if [ "${SKIP_MIGRATIONS:-0}" != "1" ]; then
  echo "[entrypoint] Running database migrations..."
  alembic upgrade head
  echo "[entrypoint] Seeding reference data..."
  python -m app.db.seed
fi

exec "$@"
