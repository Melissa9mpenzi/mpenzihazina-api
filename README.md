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

The Neon project is provisioned with the `production` branch and `neondb` database.
The API uses `DATABASE_URL`; keep the connection string in an ignored local `.env`
or a hosting-provider secret, never in source control. Use the `mpenzi-hazina-app`
role for normal API traffic. It has read/write access to the application schema,
not permission to change the schema. Use a direct owner/migration connection when
applying new Alembic revisions.

1. Push the API repository to GitHub.
2. In Render, create a Web Service from this repository or use `render.yaml`.
3. Set the environment variables listed in `.env.example`. Set `DATABASE_URL` to
   the Neon connection string for `mpenzi-hazina-app`, `CORS_ORIGINS` to the exact
   deployed frontend origins, and `PUBLIC_BASE_URL` to the final API HTTPS URL
   (no trailing slash).
4. Keep `JWT_SECRET` and `CODE_PEPPER` as independent, long random secrets.
   Configure `RESEND_API_KEY` and `EMAIL_FROM` before enabling email delivery.

Neon Better Auth is provisioned, but this API still handles sign-in with its own
email-code and revocable-session implementation. Neon Auth is not currently used
by the Flutter app; migrate the client and API together before relying on it.

## Changing the database later

1. Edit `app/models.py`.
2. `alembic revision --autogenerate -m "what changed"`
3. Read the generated file in `alembic/versions/`, then `alembic upgrade head`.

New NOT NULL columns need a `server_default` so existing rows still work.

## Where the paywall goes later

`app/limits.py`, function `can_do()`. It always allows today (the free year).
