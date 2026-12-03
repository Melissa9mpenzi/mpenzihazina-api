# mpenziHazina API

FastAPI + PostgreSQL backend, plus the public pages (landing, event summary, privacy).

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # then edit DATABASE_URL, JWT_SECRET, CODE_PEPPER
alembic upgrade head
uvicorn app.main:app --reload   # http://localhost:8000  and  /docs
```

With `RESEND_API_KEY` empty, login codes are printed in the terminal instead of emailed.
For Flutter web development, the API permits localhost origins on any port. For a deployed
frontend, set `CORS_ORIGINS` to a comma-separated list of exact frontend origins (for example,
`https://app.example.com`).

## Tests

```bash
pytest -q
```

20 tests cover login rules and persistent sessions, money maths, goal progress, payment history,
privacy modes, HTML escaping, link reset, committee access, updates, activity, account deletion,
and Flutter web CORS.
They run on SQLite, so no database setup is needed.

## Deploy (Render + Neon)

1. Push to GitHub.
2. Neon: create a project, copy the connection string.
3. Render: New > Web Service > this repo (or Blueprint using `render.yaml`).
4. Set the environment variables listed in `.env.example`
   (`PUBLIC_BASE_URL` is your final https address, no trailing slash).
5. Start command: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`

## Changing the database later

1. Edit `app/models.py`.
2. `alembic revision --autogenerate -m "what changed"`
3. Read the generated file in `alembic/versions/`, then `alembic upgrade head`.

New NOT NULL columns need a `server_default` so existing rows still work.

## Where the paywall goes later

`app/limits.py`, function `can_do()`. It always allows today (the free year).
