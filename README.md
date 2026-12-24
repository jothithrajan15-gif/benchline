# BENCHLINE

**Every repair has a place. Every item has a story.**

BENCHLINE is a full-stack operating system for community repair events. Organisers manage the repair floor, technicians claim and update repair jobs, and visitors register and privately track an item without creating an account.

## Current implementation

The first complete end-to-end MVP path is implemented:

1. Organiser creates an account and opens an event.
2. Visitor registers an item from a public event link and receives a private tracking token.
3. Organiser triages the ticket and moves it into the queue.
4. Organiser creates a one-time technician invitation; the technician accepts it and signs in.
5. Technician claims the ticket. Claiming is atomic and the database allows only one active repair per technician.
6. Technician records a diagnosis and moves the repair through its permitted states.
7. The visitor's private tracking page receives updates over WebSockets and can confirm collection once the item is ready.
8. Organiser can view an event summary and export a CSV.

Other included functionality: inventory records and atomic part consumption, event capacity limits, technician queue, team invites, demo data, responsive UI and a saved event-report snapshot.

## Stack

- Frontend: React, TypeScript, Vite, React Router, Lucide icons
- Backend: Python, FastAPI, Pydantic, SQLAlchemy
- Database: SQLite (WAL mode, foreign keys, busy timeout); PostgreSQL URL support via `psycopg`
- Live updates: native WebSockets
- Password hashing: Argon2id
- Staff sessions: random opaque tokens; only SHA-256 token hashes stored in the database; HTTP-only cookies
- Tests: pytest, FastAPI TestClient, HTTPX

## Windows setup (PowerShell)

Requirements: Python 3.11+ (3.12 recommended), Node.js 20+ and npm.

### 1. Extract and open the project

Open PowerShell in the `BENCHLINE` project directory.

### 2. Create a Python environment

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r backend\requirements.txt
```

If PowerShell blocks activation, use this command for the current terminal session:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 3. Configure environment variables

```powershell
Copy-Item .env.example .env
```

For local evaluation, the example enables demo seeding. Change `DATABASE_URL` or demo options as needed. Never commit `.env`.

### 4. Start the API

```powershell
cd backend
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open a second PowerShell window at the project root.

### 5. Start the frontend

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL shown in the terminal (normally `http://localhost:5173`). Vite proxies `/api` and `/ws` to FastAPI on port 8000.

### 6. Try the demo

Click **Explore demo data** on the landing page. When `ENABLE_DEMO_SEED=true`, the app creates a sample event, visitor tickets, two technicians and parts inventory. The demo dialog displays local demo staff credentials. These sample accounts are for local evaluation only.

To use the demo organiser account directly, the default local credentials are:

- Email: `organiser@benchline.demo`
- Password: `BenchlineDemo!2026`

### 7. Run automated tests

From the project root:

```powershell
cd backend
pytest -q
```

### 8. Run the production container locally

From the project root:

```powershell
Copy-Item .env.example .env
# Set COOKIE_SECURE=false for local http testing. For HTTPS hosting set it to true.
docker compose up --build
```

Open `http://localhost:8000`. The SQLite database is stored in the Docker named volume `benchline_data`.

## Database and migrations

The default database is SQLite at `backend/benchline.db` when started from the backend directory. Set `DATABASE_URL` to a PostgreSQL SQLAlchemy URL such as:

```text
postgresql+psycopg://benchline:password@host:5432/benchline
```

An Alembic baseline is included. From `backend/`, initialise or apply migrations with:

```powershell
alembic upgrade head
```

For a real production migration path, create new Alembic revisions for every schema change; do not edit an already-applied revision.

## Security notes

- Organiser registration and staff login use Argon2id password hashing.
- Staff sessions are opaque random values in HTTP-only, SameSite=Lax cookies; only token hashes are persisted.
- `COOKIE_SECURE=true` is required on HTTPS hosting.
- Mutating requests with an Origin header are restricted to the same origin.
- Pydantic validates request bodies; the API checks event membership and role permissions.
- Login failures are recorded in the database and trigger a temporary 15-minute lock after five failures within the tracking window.
- Visitor tickets use high-entropy tracking tokens. The token is never returned from a later ticket lookup.
- Ticket claims and part consumption use conditional database updates. A partial unique index also prevents one technician from holding multiple active repairs.
- `ENABLE_DEMO_SEED` must be `false` in production. Demo seed credentials must never be exposed on a public production system.
- A database-backed API rate limiter applies a general per-IP request ceiling; authentication and public intake endpoints have additional limits.

## Real-time behaviour

Staff subscribe to `/ws/events/{event_id}` using their session cookie. Visitors subscribe to `/ws/tickets/{ticket_number}?token=...` using the private ticket token. A committed change is broadcast to connected clients. Clients must refetch after reconnecting so missed messages cannot leave the screen stale.

## Public deployment (free-tier prototype)

The included Dockerfile builds React and runs FastAPI from one origin. The server serves the compiled Vite output and WebSockets from the same host. GitHub Pages is **not** suitable for this full-stack application because it cannot run the Python API, database transactions or WebSocket server.

A one-click prototype deployment is available through Render:

[Deploy BENCHLINE to Render](https://render.com/deploy?repo=https://github.com/jothithrajan15-gif/benchline)

The Blueprint provisions a Docker web service and a PostgreSQL database in Singapore. It sets `COOKIE_SECURE=true` and `ENABLE_DEMO_SEED=false`; the public deployment starts with a clean database, so register the first organiser account after deployment.

**Free-tier limits to understand before using real event data:**

- Render's free web service spins down after 15 minutes without inbound traffic; the next start can take about a minute.
- Render's free Postgres database is limited to 1 GB and expires 30 days after creation. Upgrade it before expiry or change `DATABASE_URL` to a persistent PostgreSQL provider such as Neon.
- Free service filesystems are ephemeral. BENCHLINE uses the linked PostgreSQL database rather than local SQLite for hosted data.

### Deployment steps

1. Open the Render deployment link above and sign in.
2. Connect GitHub and grant Render access to `jothithrajan15-gif/benchline`.
3. Review the Blueprint. It should show one web service and one Postgres database, both in Singapore.
4. Click **Deploy Blueprint**. Render builds the React frontend in Docker, installs the FastAPI backend, provisions Postgres and checks `/api/health`.
5. When the service shows **Live**, open its `.onrender.com` URL, register an organiser and create an event.
6. Exercise visitor registration, technician invitation, queue updates and the event report before using it for an actual event.

This free configuration is for a prototype, not continuous production service. For ongoing event records, upgrade the database before day 30 or use an external persistent Postgres database from the start. For an actual repair event with important personal or operational data, use an always-on application tier and a database with a backup/restore plan.

Before any production deployment:

1. Use a persistent PostgreSQL database or SQLite on a persistent disk.
2. Set `COOKIE_SECURE=true` and `ENABLE_DEMO_SEED=false`.
3. Never expose demo credentials on a public production service.
4. Configure HTTPS and a trusted reverse proxy.
5. Add monitoring, backups, log retention and an operational data-retention policy.

## Known limitations / unfinished work

- This is an MVP, not a certified production service. It has not been load-tested under large event traffic.
- Invite creation returns a one-time URL; it does not send email. Organisers copy and share the link themselves.
- The visitor tracking URL contains a bearer token in its query string. Treat the complete URL as private; a future hardening pass should add referrer controls and optional token rotation.
- The dashboard summary and CSV are implemented; report scheduling, PDF export and long-term trend charts are not.
- The included concurrency test exercises two simultaneous technician claims on SQLite. Multi-process PostgreSQL stress testing is not yet performed.
- WebSocket tests are not yet automated end-to-end. Reconnection forces a data refetch in the UI only on component remount; production resilience work should add heartbeat/retry backoff and explicit resync on socket reopen.
- The backend creates tables on startup for ease of local use. Use Alembic migrations in deployed environments.
- Visual verification at physical 360, 768 and 1440 px viewports is not yet complete; use browser testing at those widths before calling the UI fully accepted.

## Project structure

```text
BENCHLINE/
├── frontend/       # React + TypeScript + Vite
├── backend/
│   ├── app/        # FastAPI routes, models, schemas and services
│   ├── migrations/ # Alembic baseline
│   └── tests/      # API, permissions and concurrency tests
├── Dockerfile
├── docker-compose.yml
├── .env.example
└── README.md
```
