#!/bin/bash
set -e

# Pre-flight: verify write access to storage directory when running migrations
if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    touch /app/data/.perm_check && rm -f /app/data/.perm_check || {
        echo "[FATAL] /app/data is not writable by user $(whoami) (UID $(id -u))"
        exit 1
    }

    # Ensure a unique persistent JWT secret when not explicitly provided via env
    if [ -z "${JWT_SECRET_KEY}" ]; then
        SECRET_FILE="/app/data/.jwt_secret"
        if [ ! -f "${SECRET_FILE}" ]; then
            python -c "import secrets; print(secrets.token_urlsafe(48))" > "${SECRET_FILE}"
            chmod 600 "${SECRET_FILE}"
        fi
        export JWT_SECRET_KEY
        JWT_SECRET_KEY="$(cat "${SECRET_FILE}")"
    fi

    echo "==> Running Alembic migrations..."
    alembic upgrade head

    if [ "${SEED_SAMPLE_USERS}" = "true" ]; then
        echo "==> Seeding sample users..."
        python scripts/seed_users.py
    fi
fi

if [ "$#" -gt 0 ]; then
    echo "==> Starting command: $*"
    exec "$@"
fi

echo "==> Starting Uvicorn server..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
