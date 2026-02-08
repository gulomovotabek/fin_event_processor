# Event Processor

Production-grade asynchronous event ingestion and processing pipeline. Ingests events via REST API, processes them asynchronously via Celery workers, handles retries with exponential backoff, and maintains a full audit trail.

## Tech Stack

- **API:** FastAPI (async, asyncpg)
- **Database:** PostgreSQL (authoritative state store)
- **Queue:** Redis (Celery broker/backend only)
- **Workers:** Celery (sync, psycopg2)
- **Auth:** JWT (HS256) with access/refresh tokens
- **Logging:** structlog (JSON in prod, console in dev)
- **CI:** GitHub Actions (ruff, mypy, pytest)

## Architecture

```
                        ┌─────────────┐
   Client ─────────────>│  FastAPI API │
                        │  (asyncpg)  │
                        └──────┬──────┘
                               │ dispatch
                        ┌──────▼──────┐         ┌───────────┐
                        │    Redis    │────────>│  Celery    │
                        │   (broker)  │         │  Workers   │
                        └─────────────┘         │ (psycopg2) │
                                                └──────┬─────┘
                        ┌──────────────────────────────┘
                        │
                  ┌─────▼─────┐
                  │ PostgreSQL │  Single source of truth
                  └───────────┘
```

### Event State Machine

```
                  ┌──────────┐
   Ingestion ────>│  pending  │<─────┐
                  └────┬─────┘      │
                       │            │ retry (retryable + attempts < max)
                       v            │ or admin manual retry
                  ┌──────────┐      │
                  │processing │──────┘
                  └──┬───┬───┘
                     │   │
           success   │   │  fatal OR attempts >= max
                     v   v
               ┌─────────┐  ┌────────┐
               │processed │  │ failed │
               └─────────┘  └────────┘
```

### Key Design Decisions

| Decision | Chosen | Why |
|----------|--------|-----|
| Pagination | Cursor (keyset) | O(log n) at scale, no page drift |
| Retries | Domain-level (DB + Beat) | PostgreSQL durability, survives Redis loss |
| DB locking | `SELECT FOR UPDATE SKIP LOCKED` | Zero contention, ideal for task queue |
| Unknown errors | Treated as retryable | Fail open, bounded by max_attempts |
| DB drivers | Dual (asyncpg + psycopg2) | Clean async/sync separation |
| Task ack | `acks_late` | At-least-once delivery |
| Project layout | Layer-based | 3 entities -- feature folders premature |

## API Endpoints

All endpoints are mounted under `/api/v1`.

### Auth

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/auth/register` | None | Create user (201) |
| POST | `/auth/login` | None | OAuth2 form login, returns access + refresh tokens |
| POST | `/auth/refresh` | None | Exchange refresh token for new token pair |

### Events

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/events` | User | Idempotent ingestion (201 new, 200 duplicate) |
| GET | `/events` | User | Cursor-paginated list with filters |
| GET | `/events/{id}` | User | Event detail with processing attempts |

### Admin

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/admin/events/{id}/reprocess` | Admin | Retry single failed event (202) |
| POST | `/admin/events/reprocess-failed` | Admin | Bulk retry failed events (202) |

### Health

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/health` | None | DB, Redis, Celery status (200/503) |

## Quick Start

### Prerequisites

- Python 3.12+
- PostgreSQL
- Redis
- Docker & Docker Compose (optional)

### Docker Compose

```bash
# Start all services (postgres, redis, api, worker, beat)
make up

# Check health
curl http://localhost:8000/api/v1/health

# View logs
make logs

# Stop
make down
```

### Local Development

```bash
# Create virtual environment
python -m venv .venv
source .venv/bin/activate

# Install with dev dependencies
make dev

# Copy and configure environment
cp .env.example .env

# Run migrations
make migrate

# Start API server
uvicorn app.main:app --reload

# Start Celery worker (separate terminal)
celery -A app.worker.celery_app:celery_app worker --loglevel=info

# Start Celery beat (separate terminal)
celery -A app.worker.celery_app:celery_app beat --loglevel=info
```

## Configuration

Configuration is managed via environment variables (see `.env.example`):

| Variable | Default | Description |
|----------|---------|-------------|
| `POSTGRES_HOST` | `localhost` | Database host |
| `POSTGRES_PORT` | `5432` | Database port |
| `POSTGRES_USER` | `postgres` | Database user |
| `POSTGRES_PASSWORD` | `postgres` | Database password |
| `POSTGRES_DB` | `eventprocessor` | Database name |
| `REDIS_HOST` | `localhost` | Redis host |
| `REDIS_PORT` | `6379` | Redis port |
| `SECRET_KEY` | `CHANGE-ME-IN-PRODUCTION` | JWT signing key |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | Access token TTL |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | Refresh token TTL |
| `DEFAULT_MAX_ATTEMPTS` | `5` | Max processing attempts per event |
| `ENVIRONMENT` | `development` | `development` or `production` |

## Usage Example

```bash
# Register
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "user@example.com", "password": "SecurePass123!"}'

# Login
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -d "username=user@example.com&password=SecurePass123!" \
  | jq -r .access_token)

# Ingest event
curl -X POST http://localhost:8000/api/v1/events/ \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "external_id": "txn-001",
    "source": "payment-gateway",
    "type": "payment.completed",
    "payload": {"amount": 99.99, "currency": "USD"}
  }'

# Same event again returns 200 (idempotent)
# The worker picks it up automatically and processes it

# List events with filters
curl "http://localhost:8000/api/v1/events/?status=pending&limit=10" \
  -H "Authorization: Bearer $TOKEN"

# Get event detail with processing attempts
curl http://localhost:8000/api/v1/events/{event_id} \
  -H "Authorization: Bearer $TOKEN"
```

## Project Structure

```
app/
├── api/                    # HTTP layer (routers, schemas)
│   ├── auth/               # Registration, login, token refresh
│   ├── events/             # Event CRUD with cursor pagination
│   ├── admin/              # Admin reprocessing endpoints
│   └── health/             # Health check (DB, Redis, Celery)
├── core/                   # Cross-cutting concerns
│   ├── security.py         # JWT + bcrypt password hashing
│   ├── exceptions.py       # RetryableError, FatalError
│   ├── logging.py          # structlog configuration
│   └── middleware.py       # Correlation ID middleware
├── db/
│   └── session.py          # Dual engines: asyncpg + psycopg2
├── models/                 # SQLAlchemy ORM models
├── repositories/           # Data access layer
├── services/               # Business logic layer
└── worker/                 # Celery tasks and beat schedule
    ├── tasks.py            # process_event, retry_due_events, detect_stuck_events
    └── beat_schedule.py    # Periodic task schedule
```

## Testing

```bash
# Run all tests with coverage
make test

# Run specific test suites
pytest tests/unit/ -v
pytest tests/integration/ -v
pytest tests/worker/ -v
```

**46 tests, 91% coverage** across three test layers:

- **Unit tests** -- Service logic with mocked repositories
- **Integration tests** -- Full HTTP cycle with real PostgreSQL via `httpx.AsyncClient`
- **Worker tests** -- Celery tasks with real PostgreSQL and monkeypatched processing

## Database Schema

Three tables: `users`, `events`, `processing_attempts`.

Key constraints and indexes:
- `UNIQUE(external_id, source)` on events for idempotent ingestion
- `CHECK(status IN ('pending', 'processing', 'processed', 'failed'))` for DB-level enforcement
- `INDEX(status, created_at)` for filtered listing queries
- `INDEX(next_retry_at)` for retry polling
- `SELECT FOR UPDATE SKIP LOCKED` for zero-contention task acquisition

## Processing Details

### Retry Strategy

Exponential backoff with full jitter:
```
delay = random(0, min(max_delay, base * 2^attempt))
```
Capped at 1 hour. Full jitter maximizes spread and reduces thundering herd on recovering downstream services.

### Periodic Tasks (Celery Beat)

| Task | Interval | Description |
|------|----------|-------------|
| `retry_due_events` | 30 sec | Dispatches pending events with `next_retry_at <= now()` |
| `detect_stuck_events` | 5 min | Recovers events stuck in `processing` for >10 min |

### Error Taxonomy

- **RetryableError** -- Transient failures (timeouts, 5xx). Schedules retry.
- **FatalError** -- Permanent failures (validation, 4xx). Marks event as failed.
- **Unknown exceptions** -- Treated as retryable, bounded by `max_attempts`.

## Linting and Formatting

```bash
# Lint
make lint

# Format
make format

# Full check (lint + format + type check)
make check
```

Tools: ruff (linting + formatting), mypy (type checking).
