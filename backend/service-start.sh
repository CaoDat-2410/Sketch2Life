#!/bin/sh
set -eu

python -m alembic upgrade heads

if [ "${SKETCH2LIFE_EMAIL_WORKER_ENABLED:-false}" = "true" ]; then
  case "${SKETCH2LIFE_EMAIL_PROVIDER:-smtp}" in
    resend)
      if [ -z "${SKETCH2LIFE_RESEND_API_KEY:-}" ]; then
        echo "Email worker enabled but Resend API key is missing" >&2
        exit 1
      fi ;;
    smtp)
      if [ -z "${SKETCH2LIFE_SMTP_HOST:-}" ]; then
        echo "Email worker enabled but SMTP host is missing" >&2
        exit 1
      fi ;;
    *) echo "Unsupported email provider" >&2; exit 1 ;;
  esac
  exec python /app/backend/service_processes.py
fi

exec python -m uvicorn sketch2life.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}"
