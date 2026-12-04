# GymFlow backend

FastAPI API for GymFlow, backed by the PostgreSQL tables in the supplied `Gym` schema. The frontend source is intentionally unchanged.

## Deploy the backend to Vercel without GitHub

Vercel's Python runtime supports FastAPI. This backend sets its app entry point in `pyproject.toml`; deploy with the Vercel project root set to this `backend/` directory.

1. Sign in with the Vercel CLI from `backend/` using `vercel login`.
2. Link this directory to a Vercel project, or create a separate backend project with `vercel`.
3. In that Vercel project's environment settings, add:
   - `ENVIRONMENT=production`
   - `DATABASE_URL` — the PostgreSQL/Neon connection string; use the pooled Neon URL for serverless use.
   - `JWT_SECRET_KEY` — a private random value with at least 32 characters.
   - `BACKEND_CORS_ORIGINS` — the exact origin of the existing site, such as `https://gym-flow-indol.vercel.app`.
4. Deploy directly from this folder with `vercel --prod`. This uploads the local backend to Vercel and does not push code to GitHub.

Never put production secrets in this repository or send them in chat. The production settings reject a missing or placeholder JWT secret.

## Database

The models match the existing `users`, `membership_types`, `memberships`, `payments`, `class_types`, `class_sessions`, `bookings`, and `check_ins` tables. This API does not run schema changes on each request. The supplied Neon database already has these tables, so deploying the API will leave its data in place.

For a new local database, `docker compose up --build` creates missing tables and adds labelled demo classes. It does not seed demo data in production. To make an existing account an administrator, register it first, then run `python -m app.db.promote_admin <email>` from a trusted environment connected to the database.

## API routes

- `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`
- `GET /api/v1/membership/plans`, `GET /api/v1/membership/me`, `GET /api/v1/membership/payments`
- `POST /api/v1/membership/purchase` (simulated payment; no real charge)
- `GET /api/v1/calendar/sessions?start=…&end=…`
- `POST /api/v1/calendar/sessions/{id}/book`, `DELETE /api/v1/calendar/sessions/{id}/book`
- Admin-only trainer, plan, class-type, and class-session management under `/api/v1/admin/`

The API docs are available at `/docs` after deployment. Member-specific routes use a 12-hour bearer token. Class capacity is locked during booking; full classes use a waitlist, and cancelling a confirmed booking promotes the next person.

The live frontend must already call these route paths and send the bearer token returned by this API. No frontend files were changed, so this backend deployment alone will not add new screens to a frontend that does not already use these routes.

## Run locally

Copy the root `.env.example` to `.env`, set a private `JWT_SECRET_KEY`, then run `docker compose up --build`. The API is at <http://localhost:8000>.
