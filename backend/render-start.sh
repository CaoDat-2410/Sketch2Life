#!/bin/sh
set -eu

python -m alembic upgrade heads
exec python -m uvicorn sketch2life.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}"
