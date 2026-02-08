#!/bin/sh
set -e

# Run migrations (only the first service to start will actually apply them;
# subsequent services will see "already at head" and proceed instantly)
echo "Running database migrations..."
alembic upgrade head

# Start based on SERVICE_TYPE env var
case "${SERVICE_TYPE}" in
    api)
        echo "Starting API server..."
        exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers "${WORKERS:-2}"
        ;;
    worker)
        echo "Starting Celery worker..."
        exec celery -A app.worker.celery_app:celery_app worker --loglevel=info --concurrency="${CONCURRENCY:-4}"
        ;;
    beat)
        echo "Starting Celery beat..."
        exec celery -A app.worker.celery_app:celery_app beat --loglevel=info
        ;;
    *)
        echo "ERROR: Unknown SERVICE_TYPE: '${SERVICE_TYPE}'"
        echo "Must be one of: api, worker, beat"
        exit 1
        ;;
esac
