# BENCHLINE implementation status

## Implemented in this source package

- React + TypeScript + Vite frontend structure and responsive REPAIR BAY design system.
- FastAPI API, SQLAlchemy models, SQLite configuration and PostgreSQL URL support.
- Organiser registration/login/logout using Argon2id and HTTP-only session cookies.
- One-time technician invitations.
- Public event page, anonymous visitor intake, private token-based ticket tracking.
- Event queue, technician workbench, claim/release and status transitions.
- Atomic claim operation, one-active-repair-per-technician partial unique index and ticket version checks.
- Atomic event capacity counter and part-stock decrement.
- Staff and visitor WebSocket channels with reconnect/resync behaviour in the frontend.
- Event report JSON and CSV export.
- Demo seeding, environment example, Dockerfile, Docker Compose, Render blueprint and Alembic baseline.
- 11 automated backend tests, including simultaneous technician claim and WebSocket update tests.

## Verified in this environment

- `python -m pytest -q`: **11 passed**.
- `python -m compileall -q app tests`: passed.
- TypeScript/TSX syntax transpilation: zero syntax diagnostics.

## Not verified here

- `npm install` / `npm run build`: could not complete because the environment could not resolve `registry.npmjs.org` (network/DNS unavailable). The React source is included, but an actual Vite bundle has not been built here.
- Browser-level integration and responsive visual checks at exactly 360, 768 and 1440 px.
- End-to-end multi-user browser session test against a deployed instance.
- PostgreSQL integration and multi-process stress test; automated concurrency tests currently run against SQLite.
- Public hosting deployment; an account connection and a newly created GitHub repository are still required.

Do not describe the project as fully production-ready until the unverified items above have been completed.
