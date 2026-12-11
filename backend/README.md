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

`docker-compose.prod.yml` runs the Backend, Frontend, workout scheduler, and PostgreSQL 17. Its internal PostgreSQL service uses the `POSTGRES_*` settings and has no published host port. See [running the workout scheduler](#running-the-workout-scheduler) for migration and startup commands.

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

`GET /api/v1/users/me` returns the authenticated caller's profile. The shareable `public_code` is also available in `GET /api/v1/auth/me`.

```json
{
  "id": 42,
  "public_code": "usr_14f2089aa36d4e1a8b0213f498ae60bc",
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

The endpoint returns the complete updated profile using the same response shape as `GET /api/v1/users/me`. It rejects `id`, `public_code`, `role`, `is_active`, membership fields, password data, and all other unknown fields with `422 Unprocessable Entity`. An email already assigned to another account returns `409 Conflict` with `{"detail":"Email already registered."}`.

Phone numbers are backend-validated with `phonenumbers` during both registration and profile updates. Send an internationally formatted number with its country code, for example `+48 501 234 567` or `+380 50 123 4567`; valid values are stored and returned in E.164 format (`+48501234567`, `+380501234567`). Validation confirms format and plausibility only—it does not verify phone ownership or send SMS messages.

## Personal training calendar API

All calendar routes use `/api/v1/calendar` and require `Authorization: Bearer <access_token>`.
Any signed-in active user can manage their own personal workouts.

| Method and path | Success response |
| --- | --- |
| `POST /workouts` | `201` with the stored workout |
| `GET /events?from=...&to=...` | `200` with an array of matching events |
| `GET /workouts/{id}` | `200` with one visible event and its permissions |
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
The API rechecks the same permissions on each update and delete. The read routes only return
stored events. Generated workouts include [program provenance](#edit-or-skip-one-workout).

Missing or invalid credentials return `401`. Invisible or missing workouts return `404`.
Updating or deleting a visible read-only workout returns `403`. Invalid inputs return `422`,
including extra fields such as `created_by_user_id` and `can_edit`, invalid intervals, and ranges
where `from >= to`.
Swagger UI at `/docs` shows the request and response schemas.

## Workout programs

A template is a private reusable training pattern. Activation copies its name, description, cycle
length, and ordered items into an independent assignment for your personal calendar or one
coaching group. An assignment has its own version, phase, IANA time zone, status, and calendar
workouts. Each repetition of an item produces a separate numeric workout ID, shared by everyone
who can see the same group event.

Get an access token from `POST /api/v1/auth/login` and send `Authorization: Bearer <access_token>`
on every request. Swagger UI at `/docs` exposes the workout programs, program assignments, and
calendar schemas. All paths in the workflow tables below start with `/api/v1`.

### Create, edit, and preview a template

| Method and path | Request | Success response |
| --- | --- | --- |
| `GET /workout-programs` | `limit`, `offset` | `200` template page including archives |
| `POST /workout-programs` | Name, optional description, `cycle_days`, ordered `items` | `201` template |
| `GET /workout-programs/{program_code}` | Public program code | `200` template |
| `PUT /workout-programs/{program_code}` | Complete template pattern and `expected_version` | `200` edited template |
| `POST /workout-programs/{program_code}/archive` | `{"expected_version": 2}` | `200` archived template |
| `POST /workout-programs/{program_code}/preview` | `anchor_date`, `time_zone`, optional `cycles` | `200` nominal preview |

Send the following body to create a Monday, Tuesday, and Friday split.

```json
{
  "name": "Weekly strength split",
  "description": "Three lifting days each week",
  "cycle_days": 7,
  "items": [
    {"day": 1, "local_start": "06:30", "duration_minutes": 60, "title": "Leg day", "description": "Squat and Romanian deadlift"},
    {"day": 2, "local_start": "18:15", "duration_minutes": 70, "title": "Chest day", "description": "Bench press and incline dumbbell press"},
    {"day": 5, "local_start": "20:00", "duration_minutes": 40, "title": "Arm day", "description": "Curls and triceps extensions"}
  ]
}
```

The template response returns the submitted pattern with UUID `item_key` values, immutable
`public_code` in the form `prg_` plus 32 lowercase hex digits, `version` starting at 1, and
`created_at`, `updated_at`, and nullable `archived_at`. Retain each existing item's `item_key`
when editing or reordering. Omit the key to add a new item. An omitted item is removed by the
full replacement. Archival prevents future activation and editing. Existing assignments keep
their own snapshots and schedules. Owners can still read and preview an archived template.

Cycles support 1–366 calendar days and 1–128 items. A day number is one-based and must fit
the selected cycle. Multiple items can share a day and empty days are rest days. Local start
times use a wall-clock string like `"18:15"` without an offset. Durations are whole elapsed
minutes from 1 to 1,440. Names and titles are trimmed and must contain 1–120 characters.
Descriptions accept plain text up to 5,000 characters or `null`.

For a two-cycle template preview, send
`{"anchor_date":"2026-12-14","time_zone":"Europe/Warsaw","cycles":2}`. Use an IANA zone and an
ISO calendar date within 1900–9990. Preview supports 1–4 cycles and defaults to 1. Its response
includes `horizon_start`, `horizon_end_exclusive`, and `slots` with `item_key`, zero-based
`cycle_index`, `nominal_date`, `nominal_starts_at`, `nominal_ends_at`, `title`, and `description`.
Preview returns candidates starting at or after the preview instant and creates no calendar rows.

### Activate and inspect a schedule

| Method and path | Request | Success response |
| --- | --- | --- |
| `POST /program-assignments` | `program_code`, `anchor_date`, `time_zone`, optional `group_code` | `201` assignment snapshot |
| `GET /program-assignments` | `limit`, `offset`, optional `status` | `200` visible assignment page |
| `GET /groups/{group_code}/program-assignments` | `limit`, `offset`, optional `status` | `200` assignment page for that group |
| `GET /program-assignments/{assignment_id}` | Numeric assignment ID | `200` assignment snapshot |
| `GET /program-assignments/{assignment_id}/preview` | Optional `cycles` query parameter from 1–4 | `200` effective schedule preview |

To activate the weekly template for yourself, submit its code and schedule to
`POST /program-assignments`.

```json
{
  "program_code": "prg_962f7e3c34384bc58d5d176a5b017bd8",
  "anchor_date": "2026-12-14",
  "time_zone": "Europe/Warsaw"
}
```

For example, the personal assignment created on Monday before its first start can return the
following snapshot.

```json
{
  "id": 41,
  "assigned_by_user_id": 7,
  "source_version": 1,
  "name": "Weekly strength split",
  "description": "Three lifting days each week",
  "cycle_days": 7,
  "items": [
    {"item_key": "733d577c-ac00-439f-a59b-746d13e10be3", "day": 1, "local_start": "06:30:00", "duration_minutes": 60, "title": "Leg day", "description": "Squat and Romanian deadlift"},
    {"item_key": "fbbeab3a-af0a-4b6a-9e03-ea9910e7caee", "day": 2, "local_start": "18:15:00", "duration_minutes": 70, "title": "Chest day", "description": "Bench press and incline dumbbell press"},
    {"item_key": "98109196-aca4-4473-9892-006340c20dea", "day": 5, "local_start": "20:00:00", "duration_minutes": 40, "title": "Arm day", "description": "Curls and triceps extensions"}
  ],
  "anchor_date": "2026-12-14",
  "time_zone": "Europe/Warsaw",
  "status": "active",
  "version": 1,
  "activated_at": "2026-12-14T04:00:00Z",
  "updated_at": "2026-12-14T04:00:00Z",
  "paused_at": null,
  "ended_at": null,
  "target": {"kind": "personal", "user_id": 7},
  "permissions": {"can_manage": true}
}
```

To activate for a group instead, include the group's public code in the request.

```json
{
  "program_code": "prg_962f7e3c34384bc58d5d176a5b017bd8",
  "group_code": "grp_7066b1975de3462ca263b570056096ea",
  "anchor_date": "2026-12-14",
  "time_zone": "Europe/Warsaw"
}
```

The group response has its own `id` and uses
`"target":{"kind":"group","group_code":"grp_7066b1975de3462ca263b570056096ea","group_name":"Strength team"}`.
Creating it schedules that group only. A group can also use its own assignment from a template
already assigned to another group or to the coach personally. Each template and target pair allows
one ongoing assignment. Both `active` and `paused` count as ongoing. End the old assignment before
activating a fresh one for the same pair.

Personal use is available to every signed-in active user. Group activations require an open group,
ownership of the source template, and current management rights in that group. Owners and delegated
managers need an active Coach Membership and the coach role to manage the group schedule. Current
ordinary members can read the group snapshot and preview with `permissions.can_manage: false`.
The original author keeps attribution only. Leaving the group removes that author's access to the
assignment. Entitlement expiry immediately removes management permission, while generation continues.
An entitled current manager can maintain the snapshot using the assignment ID. Assignment responses
supply the full pattern and source version for group members.

Both assignment lists and the template list return `{"items":[],"limit":20,"offset":0,"has_more":false}`
when empty at the defaults. The allowed limit is 1–100. Request the next page with `offset + limit`
when `has_more` is true. Assignment status filters accept `active`, `paused`, and `ended`.

Assignment previews add `preview_start` and `preview_end_exclusive` to the same horizon fields
as template previews. Slots include `schedule_epoch`, `status`, nullable `workout_id`, nullable
`effective_starts_at` and `effective_ends_at`, and `overrides` with `time`, `title`, and
`description` flags. A `projected` slot has nominal times and no workout ID. A `scheduled`
slot has the effective interval and persisted workout ID. Hidden, skipped, and retired slots
have no effective interval in the preview. A moved workout can also appear by its effective date.
The preview includes up to 512 moved-in records, and membership visibility applies to group rows
with stored workouts.

### Edit or skip one workout

Fetch the normal calendar range from `GET /calendar/events?from=...&to=...`. For the example,
the leg-day event can look like this before a drag.

```json
{
  "id": 301,
  "created_by_user_id": 7,
  "title": "Leg day",
  "description": "Squat and Romanian deadlift",
  "starts_at": "2026-12-14T05:30:00Z",
  "ends_at": "2026-12-14T06:30:00Z",
  "created_at": "2026-12-14T04:00:00Z",
  "updated_at": "2026-12-14T04:00:00Z",
  "program": {
    "assignment_id": 41,
    "group_code": null,
    "schedule_epoch": 1,
    "item_key": "733d577c-ac00-439f-a59b-746d13e10be3",
    "cycle_index": 0,
    "nominal_date": "2026-12-14",
    "nominal_starts_at": "2026-12-14T05:30:00Z",
    "nominal_ends_at": "2026-12-14T06:30:00Z",
    "overrides": {"time": false, "title": false, "description": false}
  },
  "kind": "planned_workout",
  "can_edit": true,
  "can_delete": true
}
```

Standalone workout responses omit `program`. Program events supply it with a nullable
`group_code`. `starts_at` and `ends_at` are the effective UTC interval used by calendar range
queries. Request `GET /calendar/workouts/301` for this event by ID.

To drag this workout only, send
`{"starts_at":"2026-12-16T18:00:00+01:00","ends_at":"2026-12-16T19:00:00+01:00"}`
to `PATCH /calendar/workouts/301`. The `200` response is the updated workout with ID 301,
UTC effective times `17:00Z` and `18:00Z` on December 16, and `program.overrides.time: true`.
Its nominal times stay unchanged. A PATCH with `{"title":"Leg day and core"}` changes the title
only. Send `{"description":null}` to clear the description. The server validates the resulting
start and end even if PATCH supplies only one boundary. A drag can move outside the horizon
or overlap another workout, including a different repetition of the same item.

To skip just this repetition, call `DELETE /calendar/workouts/301`. A successful skip returns
`204` with an empty body. The durable skip eliminates the event from calendar reads and appears
in the assignment preview when its slot is in scope. Generation and phase shifts honor the
skip. Deleting a standalone workout removes its row.

Current eligible group managers edit or skip the same group workout on behalf of all members.
Use `can_edit` and `can_delete` for both personal and shared workouts. Visible workouts from a
paused or ended assignment, an old cadence, or a removed pattern item are read-only.

Group events use effective times and half-open membership intervals. A current member sees
upcoming events and an event in progress at joining. After leaving or removal, a former member
can see completed events whose intervals overlapped an actual membership interval. A workout
ending at the join instant or starting at the leave instant has no overlap with that boundary.
Rejoining can restore future visibility and still returns each workout once. Archiving the group
ends its schedules in the same transaction and removes future group events. The owner can archive
using the existing group permission even after Coach Membership expires.

### Change the entire assignment

| Method and path | Request | Effect |
| --- | --- | --- |
| `PUT /program-assignments/{assignment_id}` | Complete name, description, cycle length, and item pattern with `expected_version` | Reconcile the independent snapshot |
| `POST /program-assignments/{assignment_id}/shift` | `{"days":1,"expected_version":4}` | Shift the anchor by one local calendar day |
| `POST /program-assignments/{assignment_id}/pause` | `{"expected_version":5}` | Active → paused |
| `POST /program-assignments/{assignment_id}/resume` | `{"expected_version":6}` | Paused → active |
| `POST /program-assignments/{assignment_id}/end` | `{"expected_version":7}` | Active or paused → ended |

Successful changes return `200` with the assignment snapshot and its incremented `version`.
A shift accepts a nonzero signed whole number of days from −366 to 366. A positive shift moves
the phase later. For a three-day program with starts on December 10, 13, and 16, a one-day shift
before the first start schedules December 11, 14, and 17. Started and completed events keep their
effective times, including an event dragged into the past from a future nominal slot. Ordinary
upcoming occurrences follow the phase and reuse their workout IDs when they remain visible.
Manually moved occurrences keep their chosen times even if their nominal dates have passed.
Content-only overrides follow the new time and keep the fields the user changed. Skipped
repetitions stay skipped. Negative shifts do not create retrospective workouts.

Pause hides future workouts and stops generation. Resume uses the current phase and horizon and
does not backfill the paused period. A hidden manually moved workout can reappear at its chosen
time if it is still upcoming when the assignment resumes. Started and completed events that
were visible at the pause remain in history.

Keep the UUID of an item to edit it in place. The database identifies an occurrence by
`(assignment_id, schedule_epoch, item_key, cycle_index)`. Reordering items or shifting a schedule
keeps that identity. Removing an item retires its upcoming records and exceptions. Replacing it
with a new UUID creates fresh slots. Changing cycle length increments the cadence epoch, retires
upcoming old-epoch records and exceptions, and calculates upcoming slots in the new cadence.
Previously started and completed workouts remain visible where eligible. The assignment's IANA
time zone is established at activation. End is terminal and retires future events.

Send the version from the latest assignment detail or command response. Replaying a successful
shift with the same version returns `409` and cannot shift twice. A stale request for version 4
after a successful shift to version 5 returns `{"detail":"Version conflict. Current version is 5."}`.
Reload the assignment before retrying. Other `409` cases include duplicate activation, archived
template or group where an open resource is required, and invalid lifecycle transitions.
`401` indicates an invalid or absent token, `403` insufficient rights on a visible target,
and `404` an inaccessible or missing resource. Invalid inputs such as a zero shift, unknown
item key, or malformed time return `422`. Domain errors have a string `detail`, while schema
validation can return a list of issues in `detail`.

### How the recurring calendar fills

Cycle day 1 is the anchor date, and the next cycle starts exactly `cycle_days` local calendar days
later. A six-day cycle with items on days 1 and 3 includes the three rest days at its end. Its
items repeat on calendar days 7 and 9.

Preview, activation, reconciliation, and the worker resolve the same nominal slot. Recurrence
uses the assignment's local wall-clock start. In `Europe/Warsaw`, a spring-forward time inside
the gap advances by the gap length so 02:30 becomes 03:30. When 02:30 occurs twice in the fall,
the earlier instant is selected. Duration is elapsed time added to the UTC start and can carry
the workout into the next local date.

On local date D, the worker considers nominal starts from D inclusive to D plus one cycle exclusive.
On December 10, a three-day cycle covers December 10–12. December 13 enters the window on
December 11. In the weekly activation example, only December 14–20 are in the initial horizon.
The December 21 leg workout gets its own ID when it enters the window on December 15. A workout
may end outside the horizon. An anchor beyond today's window is valid and starts generating
when it enters range.

Each worker pass can fill a missing start within the current local-date horizon up to two minutes
after its nominal start, inclusive. For example, a Warsaw workout at midnight is outside the
horizon at 23:59:40 and eligible at 00:00:10. Its start stays at 00:00. Activation, resume, and
schedule changes still apply their own cutoff, so a worker cannot fill a start that preceded
the change. Startup and one-shot passes use the same two-minute limit. After longer downtime,
the worker leaves older missing starts unfilled and preserves stored history.

### Frontend walkthrough

1. Use the `prg_…` program code to edit, archive, preview, or activate a private template.
2. Use the numeric assignment ID to load its snapshot, show effective previews, edit its pattern,
   pause, resume, end, or shift the schedule. Submit the latest assignment version for changes.
   For a group member, open the snapshot from the group's assignment list.
3. Use each numeric workout ID for calendar drag, content edits, and single-occurrence skip.
   Use the event's `program.assignment_id` to open the corresponding schedule. Calendar controls
   can label the three paths “Edit this workout”, “Skip this occurrence”, and “Shift schedule”.

### Running the workout scheduler

The dedicated process runs a pass at startup and waits 60 seconds between passes. The two-minute
limit includes both the configured wait and any processing delay for an assignment. Each pass
pages through active assignments in batches of 100 by default. Per-assignment transactions
commit the workout and its occurrence together. Locked assignments defer to a later pass.
Failures roll back that assignment and the pass continues. The process logs summary counts and
exception types. A one-shot pass exits nonzero on failures.

For a local run from `backend/`, set and confirm `DATABASE_URL` first. The worker uses that same
application database setting. Apply migrations with the intended `DATABASE_URL_UNPOOLED`
setting, which takes precedence for Alembic when present.

```powershell
python -m app.workout_scheduler --once
python -m app.workout_scheduler --interval-seconds 5 --batch-size 50
```

The development Compose worker is opt-in. Point the development stack at disposable PostgreSQL
before explicitly starting the worker with `docker compose --profile scheduler up -d workout-scheduler`.

For the production Compose stack, run the following from the repository root with the deployment's
`POSTGRES_*` settings and JWT secret in the environment. The backend image serves both processes.
Apply migrations before starting the scheduler for the first time.

```powershell
docker compose -f docker-compose.prod.yml up -d --wait db
docker compose -f docker-compose.prod.yml build backend
docker compose -f docker-compose.prod.yml run --rm backend python -m alembic heads
docker compose -f docker-compose.prod.yml run --rm backend python -m alembic current
docker compose -f docker-compose.prod.yml run --rm backend python -m alembic upgrade head
docker compose -f docker-compose.prod.yml run --rm backend python -m alembic current
docker compose -f docker-compose.prod.yml up -d workout-scheduler
docker compose -f docker-compose.prod.yml run --rm workout-scheduler python -m app.workout_scheduler --once
docker compose -f docker-compose.prod.yml ps workout-scheduler
docker compose -f docker-compose.prod.yml logs --tail=50 workout-scheduler
```

The scheduler has no published port and runs independently of the API workers. Check the
`scanned`, `processed`, `created`, `deferred`, and `failed` totals in its pass log.
Repeated passes can legitimately report zero new workouts. A recurring run can be verified against
disposable PostgreSQL by starting it with an active assignment whose first nominal start has just
entered the window, checking for new rows from a separate session, and restarting it to confirm
those IDs persist. This check needs no frontend or calendar request.

### Program migrations and local verification

The program chain extends coaching-group revision `20261209_0004`. Revisions `20261210_0001`
through `20261210_0004` add templates and items, assignments, occurrences with a unique optional
link from `planned_workouts`, and a group membership history index. Existing manual workout rows
keep their IDs and creator-based access. Downgrading below occurrence support deletes generated
workouts before dropping the link so older code cannot expose them as standalone personal events.
It preserves manual rows.

Before migration or scheduler checks, confirm the application and migration URLs resolve to the
intended loopback PostgreSQL instance and that `TEST_DATABASE_URL` identifies a separate disposable
database. Keep resolved credentials out of terminal output. From `backend/`, review an empty
upgrade through head, then repeat against a database upgraded to `20261209_0004` and populated
with a manual workout. After upgrading the populated database, verify the existing ID and calendar
permissions, generate a workout, downgrade to `20261209_0004`, and upgrade to head again.
Use `python -m pytest -m integration` for PostgreSQL acceptance tests and
`docker compose config --quiet` to validate Compose interpolation without showing credentials.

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

Coach access is evaluated at request time, including the exact expiry boundary. Membership
expiration processing is separate from workout scheduling.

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

## Coaching groups API

Coaching groups use the same Bearer access token as the profile and calendar APIs. All paths below start with `/api/v1`. Test the operations in Swagger UI at `/docs`, or read the application schema at `/api/v1/openapi.json`.

Each user has an immutable `usr_` code, and each group has an immutable `grp_` code. A 32-character lowercase hexadecimal suffix follows either prefix. The API trims outer whitespace and lowercases incoming codes, then requires the complete value. For example, `USR_14F2089AA36D4E1A8B0213F498AE60BC` is accepted as `usr_14f2089aa36d4e1a8b0213f498ae60bc`. Existing numeric user IDs and Bearer token subjects are unchanged. The frontend can copy the code from either `GET /auth/me` or `GET /users/me`. Only the signed-in user can read their own profile.

### Open Groups, discover and join

1. Load `GET /users/me/groups?limit=20&offset=0`. Use the caller's role and capabilities to render controls for each current membership. `archived_at` is null for open groups. The list includes archived groups while the caller remains a member.
2. Submit one pasted code to `GET /groups/search?code=...`. A group code finds that open group. A coach's user code finds the open groups they own and, while entitled, the open groups they currently manage. An active coach account with an expired plan is still discoverable by code for its owned groups. Ordinary memberships never appear through that coach's code. A valid unknown code returns an empty page. Missing, empty, incomplete or repeated codes return `422`.
3. Render the search card. `can_join` is false for current members and for full individual groups. This value reflects the time of the request. Capacity and access are checked again at admission.
4. Send `POST /groups/{group_code}/join` with `{"password":"<group-password>"}`. An accepted invitation is another way to enter. After admission, use the returned detail to open the roster and chat.

For example, the search response for a full individual group can look like this.

```json
{
  "items": [
    {
      "public_code": "grp_4af18cdc782e4d97801e3446b7b31f5c",
      "name": "First pull-up",
      "description": "Individual coaching",
      "format": "individual",
      "owner": {
        "public_code": "usr_14f2089aa36d4e1a8b0213f498ae60bc",
        "first_name": "Ada",
        "last_name": "Lovelace"
      },
      "can_join": false
    }
  ],
  "limit": 20,
  "offset": 0,
  "has_more": false
}
```

Discovery, roster, invitation and author user summaries contain their public code and first and last names. Private account and credential fields are excluded. The detail endpoint returns `404` to nonmembers, including former members.

### Create and manage a group

Send a request like this to `POST /groups`.

```json
{
  "name": "Pull-up practice",
  "description": "Coaching for a small group",
  "format": "group",
  "password": "<group-password>"
}
```

Names are trimmed and must contain 1–120 characters. Descriptions are trimmed and may contain up to 1,000 characters or be null. Passwords must contain 8–128 characters, with at least one non-whitespace character. Password whitespace is significant. Store the code returned by creation. The group and the owner's membership are committed together. Passwords are stored as Argon2id hashes and neither credential field appears in responses. Rotate a password using `PATCH /groups/{group_code}` with the new `password`. Existing memberships and valid targeted invitations remain usable.

An `individual` group has an owner and at most one other current participant. Either a client or a coach can fill that place. The group never has managers or ownership transfers. An ordinary departure or removal frees the place. A `group` allows multiple ordinary members and delegated managers. Any coach who enters through a password or invitation starts as an ordinary member in either format.

An entitled coach has an active account, the persisted coach role and a current Coach Membership. The start of its interval is inclusive and expiration is exclusive. Action permissions apply within the selected group.

| Action in an open group | Who can do it |
| --- | --- |
| Create a group | Entitled coach |
| Join an eligible group | Active account with the password or a pending targeted invitation |
| Read detail and roster, or read and post chat | Current member |
| Leave | Current non-owner member |
| Edit name or description, rotate password, invite, list or revoke invitations, remove ordinary members | Entitled owner or manager |
| Grant or revoke delegation | Entitled owner of a `group`. Grant to a current ordinary member who is an entitled coach. |
| Transfer ownership | Entitled owner of a `group`. The current member receiving ownership must be an entitled coach. |
| Archive | Owner, including after Coach Membership expiration |

A successful transfer keeps both memberships current. The former owner becomes a manager and the recipient becomes the owner. Refresh the detail and roster after changing roles. Manager rights apply only to the group in which they were granted. Owners and managers keep their stored assignments when Coach Membership expires. Group participation continues, administrative capabilities turn off, and renewal restores eligible management rights.

Group detail includes `permissions` with `can_edit`, `can_rotate_password`, `can_invite`, `can_manage_members`, `can_delegate`, `can_transfer_ownership`, `can_archive`, `can_leave` and `can_send_message`. Use the roster's target-specific capabilities to display actions on each person. A general capability permits the workflow, while the roster identifies which targets are currently eligible. A mutation always checks current permissions again.

For delegation, load `GET /groups/{group_code}/members`. Each entry includes `user`, the current `role`, `joined_at` and target-specific `permissions`. Use `can_remove`, `can_grant_manager`, `can_revoke_manager` and `can_transfer_ownership` from the row to display actions. Send `PATCH /groups/{group_code}/members/{user_code}` with `{"is_manager":true}` to grant delegation or `{"is_manager":false}` to revoke it. To transfer ownership, send this body to `POST /groups/{group_code}/transfer-ownership`.

```json
{
  "user_code": "usr_b94a22890c91404a958beb73353bc857"
}
```

### Invite a user and respond

An entitled owner or manager can invite an active user who shares their complete user code. Send this body to `POST /groups/{group_code}/invites`.

```json
{
  "user_code": "usr_b94a22890c91404a958beb73353bc857"
}
```

The management view lists invitations through `GET /groups/{group_code}/invites`. The recipient opens their inbox with `GET /users/me/group-invites`, including past invitations. The invitation includes its numeric `id`, a limited group summary, sender and recipient summaries, `state`, `created_at`, `expires_at` and `resolved_at`. An unresolved invitation can be acted on for seven days after creation. Eligibility ends at the expiry time.

| Transition from `pending` | Event |
| --- | --- |
| `accepted` | Named recipient accepts and is admitted, or joins with the group password while the invitation is live. |
| `declined` | Named recipient declines. |
| `revoked` | Authorized group management revokes it, or the owner archives the group while the invitation is live. |
| `expired` | The expiry time has passed. Lists show this effective state even before a write records the resolution. |

The recipient posts to `/group-invites/{invite_id}/accept` to enter without a password, or to `/group-invites/{invite_id}/decline` to decline. Accept returns the new member's group detail. A current invitation cannot bypass the individual capacity limit or add a duplicate membership. If a valid invitation loses a race for the last place, the API returns `409` and the invitation remains pending until another event resolves it. Group management can send `DELETE /group-invites/{invite_id}` to revoke a pending invitation.

Only one pending invitation can exist for the same recipient and group at a time. A duplicate request returns `409` while the first invitation remains valid. Existing members also yield `409` on issue. Expiry allows a fresh invitation, and a resolved invitation cannot be used again. The first valid accept or revoke under the group lock determines the outcome. Another attempt receives `409`; reload the inbox and My Groups to show the committed result. A different recipient receives `404`. Expiring a manager's Coach Membership suspends their invitation management, while existing invitations continue through their own lifecycle.

### Read and send chat messages

A current member opens chat with `GET /groups/{group_code}/messages?limit=20`. With both cursors omitted, the API returns up to the latest 20 messages, ordered by ascending ID for display. Send `before_id=<oldest-id>` to page backward and prepend that page. In either history mode, `has_more=true` indicates earlier messages. Send `after_id=<newest-id>` to poll forward and append that page. Both cursors exclude the given ID. `before_id` must be at least 1, and `after_id` can start at 0. Both are bounded by 9,223,372,036,854,775,807. Send at most one cursor per request.

If the initial page is empty, start polling with `after_id=0`. After each forward page with messages, set `after_id` to the last received ID. Fetch the next page immediately while `has_more=true`, then resume normal polling with that cursor. Keep the current cursor if a poll is empty. IDs can have gaps, so use the exact returned ID. Reads and sends are authorized on every request. Sends to the same group are serialized before IDs are allocated, so a later commit cannot appear behind a cursor advanced by an earlier poll.

Send `POST /groups/{group_code}/messages` with `{"body":"I finished the first set."}`. The body is trimmed plain text, 1–4,000 characters, and is rendered as text in the frontend. A chat read can return this page.

```json
{
  "items": [
    {
      "id": 18,
      "created_at": "2026-12-09T12:05:00Z",
      "body": "I finished the first set.",
      "author": {
        "public_code": "usr_b94a22890c91404a958beb73353bc857",
        "first_name": "Grace",
        "last_name": "Hopper"
      }
    }
  ],
  "limit": 20,
  "has_more": false
}
```

The cursor can range from 1 through 9223372036854775807. The page size defaults to 20 and supports 1–100. A `204` leave or removal, or a `404` on a later poll, ends chat access. Archived groups keep chat history readable while the caller remains a member and return `409` on sends.

### Archive and leave

Use `POST /groups/{group_code}/archive` as owner. An archived group leaves discovery and closes new joins, invitation acceptance, management mutations and message sends. Existing members can still load it from My Groups and read the roster and chat. An archived group keeps its owner. A non-owner can leave even after archiving. Leaving or removal ends the current membership interval immediately and removes the group from My Groups, including access to archived history. A later successful join to an open group creates a new interval. On a private group `404`, close the private view and reload My Groups.

### Endpoint reference

All rows can return `401`. Paths with code or pagination parameters and operations with request bodies can return `422`.

| Method and path | Caller | Success and other errors |
| --- | --- | --- |
| `GET /users/me/groups` | Signed-in user | `200` detail page |
| `GET /groups/search` | Signed-in user | `200` discovery page |
| `POST /groups` | Entitled coach | `201` detail, `403` entitlement |
| `GET /groups/{group_code}` | Current member | `200` detail, `404` missing or private |
| `PATCH /groups/{group_code}` | Entitled owner or manager | `200` detail, `403` permission, `404` missing or private, `409` archived |
| `POST /groups/{group_code}/archive` | Owner | `200` detail, `403` permission, `404` missing or private, `409` archived |
| `POST /groups/{group_code}/join` | Signed-in user with password | `200` detail, `403` wrong password, `404` missing, `409` duplicate, full or archived |
| `POST /groups/{group_code}/leave` | Current non-owner member | `204`, `404` missing or private, `409` owner |
| `GET /groups/{group_code}/members` | Current member | `200` roster page, `404` missing or private |
| `PATCH /groups/{group_code}/members/{user_code}` | Entitled owner of a group format | `200` updated roster entry, `403` permission, `404` missing group or member, `409` ineligible target or archive |
| `DELETE /groups/{group_code}/members/{user_code}` | Entitled owner or manager removing ordinary member | `204`, `403` permission or protected target, `404` missing group or member, `409` archived |
| `POST /groups/{group_code}/transfer-ownership` | Entitled owner of a group format | `200` detail as former owner, `403` permission, `404` missing group or member, `409` ineligible target or archive |
| `POST /groups/{group_code}/invites` | Entitled owner or manager | `201` invitation, `403` permission, `404` missing group or recipient, `409` duplicate, existing member or archived |
| `GET /groups/{group_code}/invites` | Entitled owner or manager | `200` invitation page, `403` permission, `404` missing or private, `409` archived |
| `GET /users/me/group-invites` | Signed-in recipient | `200` inbox page |
| `POST /group-invites/{invite_id}/accept` | Named recipient | `200` group detail, `404` missing or other recipient, `409` resolved, full, duplicate membership or archived |
| `POST /group-invites/{invite_id}/decline` | Named recipient | `200` invitation, `404` missing or other recipient, `409` invitation no longer pending |
| `DELETE /group-invites/{invite_id}` | Entitled owner or manager of the invitation's group | `204`, `403` permission, `404` missing or private, `409` resolved or archived |
| `GET /groups/{group_code}/messages` | Current member | `200` cursor page, `404` missing or private |
| `POST /groups/{group_code}/messages` | Current member of open group | `201` message, `404` missing or private, `409` archived |

### List pagination and errors

My Groups, search, roster and invitation pages echo `limit` and `offset` and return `items` and `has_more`. The default limit is 20, the allowed range is 1–100, and the default offset is 0. Request `offset + limit` for the next page when `has_more` is true. My Groups and discovery sort by ascending group ID. The roster sorts by ascending internal user ID. Both invitation lists sort newest first by invitation ID. Send public codes when selecting a group or a roster member.

An omitted or invalid token, including an inactive account, returns `401` with the Bearer challenge. Invalid inputs return `422` and a list of validation issues under `detail`. Other errors use a string `detail`. Treat `403` as an authorization or password failure, `404` as a missing or inaccessible resource, and `409` as a conflict with current state. Reload the affected views after a conflict because another request may have changed capacity, group status, a role or an invitation.

### Migration review

The coaching groups chain follows calendar revision `20261206_0001`. Revisions `20261209_0001` through `20261209_0004` add user codes, groups and membership intervals, invitations, and messages. The first revision backfills codes for existing users. Downgrading to the calendar revision drops those codes and all group data, including membership intervals and chat. Existing IDs and calendar data are retained. Upgrading again after a downgrade generates replacement user codes.

From the repository root, an authorized deployment can inspect the migration and recorded revision and then apply the feature head through the running backend service.

```powershell
docker compose exec backend python -m alembic heads
docker compose exec backend python -m alembic current
docker compose exec backend python -m alembic upgrade 20261209_0004
docker compose exec backend python -m alembic current
```

For local verification, use a disposable PostgreSQL instance and set both application and migration targets explicitly, with a separate `TEST_DATABASE_URL` where required by the integration fixtures.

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
