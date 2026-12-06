# Backend Development Setup

This guide covers the FastAPI backend in `backend/`. Run the Python commands from that directory unless a command says otherwise.

## Prerequisites

- Python 3.12 or newer (the Docker image uses Python 3.12).
- Docker Desktop, with its Linux container engine running, for Docker Compose workflows.
- Git.

## Get the code and configure the environment

Clone the repository using your team's repository URL, then enter it:

```powershell
git clone <repository-url>
cd GymFlow
```

If you already have the repository, open its root directory instead. Create the root environment file:

```powershell
Copy-Item .env.example .env
```

Set `DATABASE_URL` in the root `.env` to the Neon pooled URL for application traffic, and `DATABASE_URL_UNPOOLED` to the direct URL for migrations. Use the `postgresql+psycopg` driver and require TLS with `sslmode=require`; both URLs must point to the same Neon branch. Generate `JWT_SECRET_KEY` with `python -c "import secrets; print(secrets.token_hex(32))"` and keep it private. Do not paste credentials or secrets into documentation, source files, or Git. Keep `.env` on your machine; it must never be committed.

The development Compose stack requires `DATABASE_URL` and `JWT_SECRET_KEY`. `BACKEND_CORS_ORIGINS` defaults to `http://localhost:3000`, and `NEXT_PUBLIC_API_URL` defaults to `http://localhost:8000`. The production-like Compose file uses `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB` for its own PostgreSQL container; it does not connect that container to Neon.

## Create a Python environment and install dependencies

From the repository root, create and activate a virtual environment in `backend/` with PowerShell:

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

If PowerShell blocks activation, use the Python executable directly at `.venv\Scripts\python.exe`, or adjust the current-user execution policy according to your organization's guidance.

Install runtime dependencies:

```powershell
python -m pip install -r requirements.txt
```

For development, install the development requirements instead; that file includes the runtime requirements, plus pytest, httpx, and Ruff:

```powershell
python -m pip install -r requirements-dev.txt
```

## Run the Backend

### Run locally with Python

From `backend/`, use Uvicorn and explicitly load the root `.env`:

```powershell
python -m uvicorn app.main:app --reload --env-file ..\.env
```

The API listens on port `8000`. Swagger UI is at <http://localhost:8000/docs>. The API routes use the `/api/v1` prefix, including the liveness endpoint at `/api/v1/health` and the database check at `/api/v1/health/db`.

### Run with Docker Compose

Run these commands from the repository root. The development stack starts the Backend and Frontend; it does not start a local database, so the Backend uses the configured Neon URL.

```powershell
docker compose up --build
```

To start only the Backend:

```powershell
docker compose up --build backend
```

The development stack publishes the Backend on `localhost:8000` and the Frontend on `localhost:3000`. Swagger UI is at <http://localhost:8000/docs>. Stop the stack with `docker compose down`.

`docker-compose.prod.yml` is a separate production-like stack. It starts Backend, Frontend, and a PostgreSQL 17 container; the database is internal to the Compose network and is not published to a host port. It uses the `POSTGRES_*` variables rather than Neon. It is not required for ordinary local backend development.

## Database and Alembic migrations

The development application uses Neon PostgreSQL. Alembic manages versioned schema changes using SQLAlchemy model metadata and migration revision files. The configuration is in `alembic.ini`; run Alembic commands from `backend/` so it finds that configuration.

The project has a baseline migration and a migration for refresh-token storage. Alembic uses `DATABASE_URL_UNPOOLED` when it is set, so schema changes use a direct Neon connection rather than the pooled application URL.

Inspect the database's recorded migration revision:

```powershell
python -m alembic current
```

For a new, empty database, apply the migrations with:

```powershell
python -m alembic upgrade head
```

The baseline migration creates the initial GymFlow tables. Do not run it blindly on a database that already contains tables or data: first verify the live schema and Alembic revision with the team. Do not apply schema changes to a shared Neon database without following the team's review and deployment process.

After adding SQLAlchemy models, ensure their modules are imported by `app/models` so they register with `Base.metadata`. Then generate a candidate revision:

```powershell
python -m alembic revision --autogenerate -m "describe the schema change"
```

Open the generated file under `alembic/versions/` and review every operation manually before applying it. The current model metadata does not describe every table already present in Neon, so autogenerate may propose destructive drops. Never apply an autogenerated migration without checking it against the intended schema.

## Profile API

Profile endpoints are under `/api/v1/users/me` and require an access token from `POST /api/v1/auth/login`. Send it with every request as `Authorization: Bearer <access_token>`. The authenticated JWT identity always determines the profile being read or changed; clients cannot select a user by supplying an ID.

### Get the current profile

`GET /api/v1/users/me` returns the authenticated user's public profile:

```json
{
  "id": 42,
  "email": "ada@example.com",
  "first_name": "Ada",
  "last_name": "Lovelace",
  "phone": "+48501234567",
  "birth_date": "1815-12-10",
  "role": "client"
}
```

An omitted or invalid Bearer token returns `401 Unauthorized`.

### Update the current profile

`PATCH /api/v1/users/me` accepts any combination of `email`, `first_name`, `last_name`, `phone`, and `birth_date`. It is a partial update: omitted fields retain their stored values. `phone` and `birth_date` may be explicitly set to `null` to clear them.

```json
{
  "first_name": "Augusta",
  "phone": "+48 501 234 567"
}
```

The endpoint returns the complete updated profile using the same response shape as `GET /api/v1/users/me`. It rejects `id`, `role`, `is_active`, membership fields, password data, and all other unknown fields with `422 Unprocessable Entity`. An email already assigned to another account returns `409 Conflict` with `{"detail":"Email already registered."}`.

Phone numbers are backend-validated with `phonenumbers` during both registration and profile updates. Send an internationally formatted number with its country code, for example `+48 501 234 567` or `+380 50 123 4567`; valid values are stored and returned in E.164 format (`+48501234567`, `+380501234567`). Validation confirms format and plausibility only—it does not verify phone ownership or send SMS messages.

## Personal training calendar API

All calendar routes use `/api/v1/calendar` and require `Authorization: Bearer <access_token>`.
Any signed-in active user can manage their own personal workouts.

| Method and path | Success response |
| --- | --- |
| `POST /workouts` | `201` with the stored workout |
| `GET /events?from=...&to=...` | `200` with an array of matching events |
| `PATCH /workouts/{id}` | `200` with the stored workout |
| `DELETE /workouts/{id}` | `204` with an empty body |

To schedule a workout, send the following JSON to `POST /api/v1/calendar/workouts`.

```json
{
  "title": "Strength workout",
  "description": "Squats and pull-ups",
  "starts_at": "2026-12-08T18:00:00+01:00",
  "ends_at": "2026-12-08T19:00:00+01:00"
}
```

The server derives `created_by_user_id` from the authenticated user. Titles are trimmed and limited
to 120 characters. Optional descriptions are plain text and limited to 5,000 characters. Send
timestamps with an explicit offset or `Z`. The end must be after the start. Past and overlapping
workouts are valid. PATCH keeps omitted fields and clears the description when sent as `null`.

Compute the visible week's start and end in the calendar's display timezone before sending them
as query parameters. For a December week displayed in `Europe/Warsaw`, request
`GET /api/v1/calendar/events?from=2026-12-07T00:00:00%2B01:00&to=2026-12-14T00:00:00%2B01:00`.
The half-open range `[from, to)` includes workouts with `starts_at < to` and `ends_at > from`.
The same workout can appear in both weeks it spans. Convert the returned UTC intervals to the
display timezone and render them on the grid.

The result is ordered by `starts_at`, then `id`. A week with no matching workouts returns `[]`.
Each event includes the same `id`, `created_by_user_id`, `title`, `description`, `starts_at`,
`ends_at`, `created_at`, and `updated_at` as the write responses, plus `kind: "planned_workout"`
and the server-computed `can_edit` and `can_delete` flags. Use the flags to show editing controls.
The API independently checks the creator on each update and delete.

Missing or invalid credentials return `401`. PATCH and DELETE return `404` for missing workouts
and workouts owned by someone else. Invalid inputs return `422`, including extra fields such as
`created_by_user_id` and `can_edit`, invalid intervals, and ranges where `from >= to`.
Swagger UI at `/docs` shows the request and response schemas.

## Coach memberships

Coach access requires both the `coach` role and a currently valid Coach Membership. A successful
purchase grants both. When the entitlement expires or is cancelled, the user keeps the `coach` role
and loses access.

### Membership types

`membership_types` stores available products. Each type has a stable `code`. The Coach plan uses
the code `coach` and costs 3.00 USD for 30 days. The public catalog lists active types only.
Inactive types are retained for history.

### User memberships and lifecycle

`memberships` records a user's entitlement and preserves cancelled and expired history. Timestamps
are timezone-aware UTC values, and the valid interval is `[starts_at, expires_at)`: a membership is
not active at the exact `expires_at` boundary. Statuses are `pending`, `active`, `expired`, and
`cancelled`. The database allows only one stored active membership for the same user and type.

Trusted application code in `app.services.memberships` provides these operations:

- `create_membership(...)` creates a pending entitlement.
- `activate_coach_membership(...)` activates Coach access transactionally and sets the user's role
  to `coach`. Repeated activation while an active Coach Membership exists returns that membership.
- `cancel_membership(...)` transitions pending or active records to `cancelled` without deletion.
- `expire_memberships(...)` persists expiration for elapsed active records.
- `is_membership_active(...)` and `has_active_coach_membership(...)` check timestamps directly, so
  stale stored `active` status never grants access before periodic expiry processing runs.

No scheduler is part of this backend. A future worker can call `expire_memberships(...)` regularly to
keep statuses current, but authorization remains correct without it.

### Simulated Coach purchases

1. Load `GET /api/v1/membership-types` and find the plan whose code is `coach`.
2. With a Bearer access token, send `POST /api/v1/memberships/coach/purchase` with an empty body
   and a new UUID in the `Idempotency-Key` header.
3. On a retry of the same purchase, send the same UUID. A new purchase returns `201 Created`.
   A replay returns `200 OK` with the original payment and membership dates, even after expiry or
   a plan change.
4. Read `GET /api/v1/auth/me` for the current role and `GET /api/v1/users/me/membership`
   for current Coach entitlement.

```http
POST /api/v1/memberships/coach/purchase HTTP/1.1
Host: localhost:8000
Authorization: Bearer <access_token>
Idempotency-Key: 334551a2-0236-448b-8b91-f7df9fa06727
Content-Length: 0
```

The server derives purchase details from the active Coach plan. The receipt includes the payment
and linked membership IDs, the amount as a JSON string, currency, payment method and status, and
UTC payment and membership timestamps. `method=simulated` and `status=paid` indicate a successful
simulation. No money is collected.

A new key during an active period returns `409 Conflict` with
`{"detail":"An active Coach Membership already exists."}`. An unavailable plan returns
`{"detail":"Coach Membership plan is unavailable."}` with the same status. Missing or invalid
authentication returns `401`. A missing or malformed UUID returns `422`.

At exactly `expires_at`, Coach access ends and the membership endpoint reports `expired` for an
elapsed record stored as `active`. The user keeps the `coach` role. A fresh UUID starts a new period
when the plan is available. Replaying the previous UUID returns its old receipt.

### Payment history

`GET /api/v1/users/me/payments` uses the Bearer token to select the caller's own payments. Results
sort by creation time descending, then by ID descending. The default `limit` is 20, with a range
of 1 to 100. The default `offset` is 0, with a range of 0 to 2,147,483,647.

Each page returns `items`, `limit`, `offset`, and `has_more`. When `has_more` is true, request the
next page using `offset + limit`. A page with no matching records returns an empty `items` list.
Older records can have a null `membership_id` or `paid_at`.

For example, `GET /api/v1/users/me/payments?limit=20&offset=0` loads the first page.
Swagger UI at `/docs` shows the header and response examples.

### Public membership API

`GET /api/v1/membership-types` is public and returns active membership types only:

```json
[
  {
    "id": 1,
    "code": "coach",
    "name": "Coach Membership",
    "description": "Grants access to Coach functionality while active.",
    "duration_days": 30,
    "price": "3.00",
    "currency": "USD",
    "max_entries": null
  }
]
```

`GET /api/v1/users/me/membership` requires `Authorization: Bearer <access_token>` and always uses
the JWT subject. It returns the caller's most recently created membership (or `null`) plus current
Coach entitlement:

```json
{
  "membership": {
    "id": 12,
    "status": "active",
    "starts_at": "2026-11-20T12:00:00Z",
    "expires_at": "2026-12-20T12:00:00Z",
    "membership_type": {
      "id": 1,
      "code": "coach",
      "name": "Coach Membership",
      "description": "Grants access to Coach functionality while active.",
      "duration_days": 30,
      "price": "3.00",
      "currency": "USD",
      "max_entries": null
    }
  },
  "has_active_coach_membership": true
}
```

For users without membership, the response is
`{"membership": null, "has_active_coach_membership": false}`. The latest membership record and
the current Coach entitlement flag are evaluated independently.

### Coach authorization

Use `Depends(get_current_coach)` from `app.api.deps` on every future Coach-specific route. It first
requires a normal JWT-authenticated active user, then checks both `role == coach` and an active Coach
Membership. Missing role, pending, cancelled, expired, or elapsed memberships return `403 Forbidden`;
invalid or missing credentials return the existing `401 Unauthorized` response.

## Tests and code quality

Run the test suite and Ruff from `backend/`:

```powershell
python -m pytest
python -m ruff check app tests
```

The PostgreSQL integration tests cover client registration, profile updates, the Coach Membership
lifecycle, and simulated purchases, including concurrent requests and rollback. Tests create and
clean up their own records. Set `TEST_DATABASE_URL` to a dedicated, already-migrated test database.
Then run the tests in the development Backend container from the repository root:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://USER:PASSWORD@TEST_HOST/TEST_DATABASE?sslmode=require"
docker compose exec -e TEST_DATABASE_URL backend python -m pytest -m integration
```

Replace the placeholder locally; never put real credentials in this guide. `TEST_DATABASE_URL` must point to a separate test database, never the shared Neon application database. The tests refuse to run when its host, port, and database match `DATABASE_URL`. The development Compose Backend must be running first.

For calendar integration checks, use a disposable, migrated PostgreSQL database on loopback.
Set `TEST_DATABASE_URL` to that database and run `python -m pytest -m integration tests/test_calendar.py`
from `backend/` on the host. The calendar migration test uses a temporary schema in that database.

## Backend structure

- `app/api/` — FastAPI routers and HTTP endpoints.
- `app/core/` — application settings and shared core configuration.
- `app/db/` — SQLAlchemy base, engine, sessions, and database dependency.
- `app/models/` — SQLAlchemy model modules, imported here as they are added.
- `alembic/` — migration environment, templates, and versioned migration files.
- `tests/` — API, database session, and optional PostgreSQL integration tests.

## Troubleshooting

- **Compose reports that `DATABASE_URL` is missing:** confirm the root `.env` exists and contains a valid `DATABASE_URL`. Compose reads this file from the repository root.
- **The API cannot connect to Neon:** check the hostname, database name, network access, and TLS requirement (`sslmode=require`). Do not share the connection URL in logs or chat.
- **Docker commands cannot reach the engine:** start Docker Desktop and wait until its Linux container engine is ready.
- **A Python package or module is missing:** activate `backend/.venv` and install `requirements-dev.txt` for development. Check that Python 3.12 or newer is selected.
- **Alembic cannot find its configuration or reports no head:** run it from `backend/` and check the migration files under `alembic/versions/`.
- **Autogenerate proposes dropping existing tables:** the SQLAlchemy metadata may not include all existing Neon tables. Review the generated revision manually and do not apply unintended drops.
