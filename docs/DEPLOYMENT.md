# Preparing PetTrack V5.1.1 for online deployment

PetTrack is **not deployed** by this release. This page lists what is already prepared and what to do once the
team has chosen a host after regression testing. Nothing here depends on a particular provider, and nothing
requires paid services. Local Windows use (`python run.py`) is unchanged.

## 1. What is already in place

| Requirement | How PetTrack V5.1.1 handles it |
|---|---|
| Configuration from the environment | Every setting comes from environment variables (or `.env` locally). No source change is needed for production. |
| Hosted PostgreSQL | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, or one `DATABASE_URL` (`postgresql://user:pass@host:5432/db?sslmode=require`). Explicit `DB_*` values win over `DATABASE_URL`. |
| Database SSL | `DB_SSLMODE` (`require`, `verify-full`, …) and `DB_SSLROOTCERT` are passed to libpq for the app, `init_db.py` and `manage.py`. |
| Production WSGI server | `waitress-serve --host=0.0.0.0 --port=$PORT --call app:create_app` (Windows or Linux), or `gunicorn --bind 0.0.0.0:$PORT wsgi:app` (Linux; install `gunicorn` on the host). `wsgi.py` exposes `app`. |
| Host and port | `HOST` / `PORT` for `run.py`; the commands above take them from the host's settings. |
| Debug mode | Never enabled by configuration; `create_app()` always sets `debug = False`. |
| `APP_ENV=production` | Secure session cookie by default, HSTS header over HTTPS, generic database error message (details only in the server log), refuses to start with a short `SECRET_KEY`, `SESSION_COOKIE_SECURE=0` or an empty `DB_PASSWORD`, and `manage.py seed-demo` refuses to load fictional data. |
| HTTPS behind a proxy | `TRUST_PROXY_HOPS=1` (only if the host documents exactly one proxy) makes Flask trust that proxy's `X-Forwarded-For/Proto/Host/Port`, so sign-in throttling and the audit log see the real client IP and cookies are marked secure. Leave `0` on the shop PC. |
| CSRF, sessions, permissions | Unchanged: CSRF token on every POST, HttpOnly + SameSite=Lax cookie, roles from the database, server-side permission checks. |
| Frontend assets | All local (`static/`: compiled CSS, htmx 2.0.4, icons, DM Sans). No CDN is needed. |
| Profile pictures | Bounded JPEGs are stored in PostgreSQL and served through authenticated routes. Include them in database backup and restore tests. |
| Least-privilege database role | `init_db.py` creates `pettrack_app` with SELECT/INSERT/UPDATE only (no DELETE on business tables; ledger and audit log insert-only). |

## 2. Environment variables for production

```
APP_ENV=production
SECRET_KEY=<64 hex characters: python -c "import secrets; print(secrets.token_hex(32))">
SESSION_COOKIE_SECURE=1
DB_HOST=<host>   DB_PORT=5432   DB_NAME=<db>   DB_USER=pettrack_app   DB_PASSWORD=<strong password>
DB_SSLMODE=require              # or verify-full + DB_SSLROOTCERT=<CA file>
TRUST_PROXY_HOPS=1              # only if the host puts one HTTPS proxy in front of the app
# DB_ADMIN_USER / DB_ADMIN_PASSWORD: only on the machine that runs init_db.py, never on the web server
```

Set them in the host's "environment variables" or "secrets" screen. Do **not** upload `.env`, passwords, secret keys
or database backups with the code. The release zip contains none of them.

## 3. Database on a hosted PostgreSQL server

1. Create an empty database with the provider's tools.
2. From a trusted computer (for example the shop PC), point `.env` at the hosted server
   (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_SSLMODE`, admin login in `DB_ADMIN_USER`/`DB_ADMIN_PASSWORD`) and run:

   ```powershell
   python scripts\init_db.py --skip-create     # baseline + every migration, each once; then the grants
   python scripts\manage.py check
   ```

   `--skip-create` is needed when the provider does not allow `CREATE ROLE`/`CREATE DATABASE`. If it does not allow a
   second login role either, use the provided login as `DB_USER`; `init_db.py` then skips the grants (less isolation,
   documented in its output). If the provider forbids `REVOKE CREATE ON SCHEMA public`, ask the developers to
   comment out that one grant line for that host.
3. Create the real Owner with `python scripts\manage.py create-owner` (interactive). **Do not run `seed-demo`**:
   the fictional demonstration accounts and records must not become client records (it is blocked in production).
4. Moving the shop's real data later: `pg_dump` the shop database and `pg_restore` it into the hosted database
   (see README §11), then run `init_db.py --skip-create` again to re-apply the grants.

**Future schema changes** follow the same path: add a numbered file to `database/migrations/`, back up the hosted
database, run `python scripts\init_db.py --skip-create` against it, then deploy the new code.

## 4. Start command and health check

```
waitress-serve --host=0.0.0.0 --port=$PORT --call app:create_app
```

Open `/login` over **https://**. The sign-in page, a sign-in, and `/overview` exercise the application and the
database. Sessions require HTTPS when `SESSION_COOKIE_SECURE=1`; over plain HTTP the browser will not keep the
session cookie (by design).

## 5. Dependency notes

* `psycopg[binary]==3.2.13` ships its own libpq for Windows, macOS and Linux (x86-64 and ARM), so no system
  PostgreSQL client is needed on the host.
* `reportlab==5.0.1` is pure Python (with `pillow`); if a host cannot install it, PetTrack hides **Download PDF**
  and keeps **Print / Save as PDF**.
* `Pillow==13.0.0` is required for profile pictures. The app accepts JPG, PNG, and WebP up to 768 KiB and limits request bodies to 1 MiB. If your proxy limits request sizes, allow multipart uploads up to that existing app limit.
* `waitress==3.0.2` is already in `requirements.txt`; `gunicorn` is only needed if the host expects it.
* Python 3.12–3.14. Pin the host's Python version to the one you tested.

## 6. Checklist before going live

- [ ] Regression tests pass on the team PC (`python -m pytest`).
- [ ] Backup of the shop database taken and test-restored.
- [ ] `APP_ENV=production`, long random `SECRET_KEY`, `SESSION_COOKIE_SECURE=1`, `DB_SSLMODE` set.
- [ ] `TRUST_PROXY_HOPS` set to the number the host documents (0 if unsure; then IP throttling sees the proxy IP).
- [ ] `init_db.py --skip-create` and `manage.py check` run against the hosted database; real Owner created.
- [ ] No demo accounts (`sam`/`miguel` demo passwords) in the production database.
- [ ] Automatic database backups enabled at the provider, plus your own periodic `pg_dump`.
- [ ] Login throttling, CSRF, Owner/Staff permissions, and profile upload and removal checked on the live site.
- [ ] Printed reports load the local shop logo and display the selected report and period.
