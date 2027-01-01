# PetTrack V5.1.1 — Sam's Pet Corner

Inventory and supply-order management for Sam's Pet Corner, built with **Flask + Jinja2 + HTMX +
Psycopg 3 + PostgreSQL** and the original PetTrack V3.1 interface (Tailwind CSS, DM Sans, Lucide/Figma icons).
It runs on one Windows computer; other devices on the shop network can use it in a browser if you allow it.

## Group Members

- Theodore Megrenio
- Lance Sacay
- Trisha Nicole Jacuba
- Juhyrah Surigao

## Video Demo

[Watch the demo](https://drive.google.com/drive/folders/1xDHDvABa3abx2DeOsVG8Ztnzd_dOdWHb?usp=drive_link)

## Project Components

| Component | Technology |
|---|---|
| User Interface | HTML (Jinja2), HTMX, Tailwind CSS, JavaScript |
| Server | Python, Flask |
| Database | PostgreSQL (accessed with Psycopg 3) |

## Features

- Sign-in with Owner and Staff roles, and account access requests
- Product records, stock alerts and sales (stock out)
- Supplier records and purchase orders with Owner approval
- Delivery receiving with accepted, damaged and missing quantities
- Defective and missing item tracking
- Reports with export, and an audit log of report exports
- Search and notifications

> **Already running V5.1?** Follow [the Windows upgrade instructions](UPGRADE_V5.1.1.md).
> [Change checklist](docs/CHANGES_V5.1.1.md) · [Verification](docs/VERIFICATION_V5.1.1.md) · [Deployment preparation](docs/DEPLOYMENT.md).
> The [V5.1 upgrade guide](UPGRADE_V5.1.md) documents the previous release.
> Documentation: `docs/ERD.md` (database diagram) · `docs/BUSINESS_PROCESS_ALIGNMENT.md` ·
> `docs/IMPLEMENTATION_REPORT.md` (what was built and tested) · `docs/ASSUMPTIONS.md` (open questions for the client) ·
> `docs/screenshots/` and `docs/visual-comparison/` (V3.1 vs V5) · `legacy/PetTrackV3.1.zip` (original V3.1, unmodified).

---

## 1. Required software

| Software | Version | Notes |
|---|---|---|
| Windows | 10 or 11 | |
| Python | **3.12 – 3.14** (64-bit) | python.org installer → tick **"Add python.exe to PATH"** (the team PC uses 3.14.5) |
| PostgreSQL | **16 – 18** | EDB installer; includes **pgAdmin 4** and `pg_dump` (the team PC uses 18.4) |
| VS Code | any recent | optional, recommended |
| Node.js | 20 LTS or newer | *optional* — only to rebuild the CSS (`static/css/app.css` is already compiled) |

Remember the password you choose for the `postgres` user during the PostgreSQL installation.

Optional: add PostgreSQL's tools to PATH so `pg_dump`/`psql` work in PowerShell
(Start → "Edit the system environment variables" → Path → add `C:\Program Files\PostgreSQL\17\bin`).

## 2. Extract the project

Extract `PetTrackV5.1.1.zip`, e.g. to `C:\Projects\PetTrackV5.1.1`, then open that folder in VS Code
(**File → Open Folder**) and open a terminal (**Terminal → New Terminal**, PowerShell).

```powershell
cd C:\Projects\PetTrackV5.1.1
```

## 3. Virtual environment and dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # the prompt now starts with (.venv)
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If PowerShell says *"running scripts is disabled"*, run once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` and activate again.
Activate the environment every time you open a new terminal.

## 4. Configure `.env`

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"     # copy the output into SECRET_KEY
code .env
```

Fill in:

* `SECRET_KEY` – the random value you just generated (never share it).
* `DB_PASSWORD` – **choose a new password** for the application login `pettrack_app`.
* `DB_ADMIN_PASSWORD` – the `postgres` password from the installation (or leave it blank to be asked).

`.env` stays on this computer. Do not commit, email or zip it.

## 5. Create the database (once)

```powershell
python scripts\init_db.py
```

This uses the `postgres` admin login **only for setup**. It:
1. creates the login role `pettrack_app` (with your `DB_PASSWORD`) and the database `pettrack_db`,
2. applies `database/schema.sql` and any files in `database/migrations/` (each only once),
3. grants `pettrack_app` only what the app needs (no DELETE on business tables; the stock ledger
   and audit log are insert-only).

It never drops, empties or reseeds anything, so it is safe to run again (e.g. after an update).
Prefer pgAdmin? Create the role and database there, then run `python scripts\init_db.py --skip-create`.

## 6. Accounts

**Option A – real shop use: create the Owner**

```powershell
python scripts\manage.py create-owner
```

`create-owner` asks for the full name, a **username** (used to sign in, e.g. `sam`), an email address
(kept for records and recovery) and a password.
Then sign in as the Owner and add Staff under **profile menu → Staff accounts → Add staff account**
(a username is suggested from the name and can be changed; PetTrack shows a one-time temporary password;
Staff must change it at first sign-in). The Owner can change any username later with the **Username** button.
Staff can also use **Request access** on the login page; those accounts stay *Pending* with no access
until the Owner approves them. Nobody can choose the Owner role at sign-up.

**Option B – demonstration data (fictional)**

```powershell
$env:DEMO_OWNER_PASSWORD = "choose-a-demo-password-1"
$env:DEMO_STAFF_PASSWORD = "choose-another-demo-password-2"
python scripts\manage.py seed-demo
```

Loads 53 products, 5 fictional suppliers, 16 purchase orders, 13 deliveries, 500+ sales and 11 incidents
over the last 60 days (dates are relative to today, Asia/Manila), all reconciled with the stock ledger.
It only runs on an empty database and refuses to run when `APP_ENV=production`. Demo sign-ins:

| Username | Email (also accepted) | Name (fictional) | Role |
|---|---|---|---|
| `sam` | `owner@pettrack.example` | Samantha Reyes | Owner |
| `miguel` | `staff@pettrack.example` | Miguel Dela Cruz | Staff |

(If you skip the environment variables, the command asks for the two passwords.)
Other demo people (Paolo Villanueva, Angela Ramos) appear in history but cannot sign in;
Joshua Abad is a pending access request for you to approve.

## 7. Start PetTrack

```powershell
python run.py
```

Open **http://127.0.0.1:5000** in Chrome or Edge. Stop with **Ctrl+C**.
Records are stored in PostgreSQL, so everything is still there after a restart.

## 8. One-time offline assets (recommended)

```powershell
python scripts\fetch_vendor.py
```

Downloads **htmx 2.0.4** (checked against its published SHA-384 hash) and the **Dokdo** font for the
login tagline into `static/`. After that PetTrack needs no internet connection.
Without htmx, every feature still works, but screens switch with normal page loads instead of HTMX
partial swaps. If you prefer npm: `npm install` then `python scripts\fetch_vendor.py` copies htmx
from `node_modules`.

## 9. Automated tests

The tests create and **drop** separate databases called `pettrack_test` and `pettrack_migration_test`
(names must end in `_test`). They never touch `pettrack_db`.

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest                     # backend, database, security and concurrency tests

# optional browser tests
python -m pip install playwright==1.63.0
python -m playwright install chromium
python -m pytest tests\browser -v
```

The HTMX browser tests run only when `static\vendor\htmx.min.js` is present (it is included).

## 10. Rebuilding the CSS (only after changing styles or classes)

```powershell
npm install
npm run build:css        # Tailwind CSS 3.4.17 → static/css/app.css
```

Tailwind scans `templates/**/*.html` and `static/js/**/*.js`, so classes added from JavaScript are included.
V5.1 note: the shared components (`.pt-page`, `.pt-kpi`, `.pt-combo`, `.pt-select`, `.pt-export`, `.po-doc`) are plain CSS at
the end of `static/src/tailwind.css`. A handful of new utility classes were added by hand to the end of the compiled file
(marked "V5.1 utilities"); a rebuild regenerates them from the templates, so rebuilding is safe.

## 11. Backup and restore

```powershell
python scripts\manage.py backup                      # → backups\pettrack_YYYYMMDD_HHMM.dump
python scripts\manage.py check                       # connection + stock-ledger reconciliation check
```

Restore into a new, empty database (pgAdmin: right-click the database → **Restore…**, or):

```powershell
createdb -U postgres pettrack_restored
pg_restore -U postgres --no-owner -d pettrack_restored backups\pettrack_20261209_2115.dump
```

Copy backups to another drive or cloud folder regularly. To switch to a restored copy, change
`DB_NAME` in `.env`, run `python scripts\init_db.py --skip-create` (re-grants the app role) and restart.

**Moving existing records into PetTrack:** there is no automatic import of the old browser
(localStorage) data, because it was demonstration data. Enter real products through the Products page
(the opening quantity becomes an "Opening balance" stock movement), or ask the developers to prepare a
one-off SQL migration in `database/migrations/` from a verified stock count.

## 12. Password help

* **Staff forgot their password:** Owner → Staff accounts → **More** → **Reset password** (one-time temporary password).
* **Owner forgot their password:** on the shop computer, `python scripts\manage.py reset-password sam` (username or email).
* **Forgot a username:** the Owner sees every username in Staff accounts; signing in with the email address also works.
  On the shop computer: `python scripts\manage.py set-username old-name new-name`.
* No emails are sent; PetTrack has no mail service.

## 13. Development-only reset (destructive)

`python scripts\reset_dev_db.py --database pettrack_dev [--seed]` deletes **everything** in a database
whose name ends in `_dev`, `_test` or `_demo`, after offering a backup and asking you to type the name.
It refuses to touch `pettrack_db`.

## 14. Common problems

| Message / symptom | Fix |
|---|---|
| `python` not recognised | Reinstall Python with "Add to PATH", or use `py` instead of `python`. |
| "Database unavailable" page | Start the service: Services → `postgresql-x64-17` → Start. Check `DB_HOST`/`DB_PORT`. |
| `password authentication failed for user "pettrack_app"` | `DB_PASSWORD` in `.env` differs from the role's password. Change it in pgAdmin (Login/Group Roles → pettrack_app → Definition) or in `.env`. |
| `password authentication failed for user "postgres"` | Wrong `DB_ADMIN_PASSWORD`. |
| `permission denied for table …` | Run `python scripts\init_db.py --skip-create` to re-apply grants. |
| `SECRET_KEY is not set` | Fill in `.env` (step 4). |
| Port 5000 busy | Add `PORT=5050` to `.env`. |
| `pg_dump was not found` | Add PostgreSQL's `bin` folder to PATH (section 1). |
| Signed out unexpectedly | Sessions end after 30 minutes without activity (7 days with *Remember me*), or after a password change / account disable. |

## 15. Using PetTrack from a tablet (optional)

Set `HOST=0.0.0.0` in `.env`, allow Python through Windows Firewall for *Private* networks only, and
open `http://<this-PC's-IP>:5000` on the tablet. Keep it on the shop's private Wi-Fi.
PetTrack uses plain HTTP locally. Before exposing it beyond the shop network, serve it over HTTPS
and follow `docs/DEPLOYMENT.md` (`APP_ENV=production`, `SESSION_COOKIE_SECURE=1`, `TRUST_PROXY_HOPS`).

## 16. Demonstration script (about 10 minutes)

1. Sign in as **Staff** with the username `miguel` → Dashboard shows *Active Products* with the units in stock; Reports is not in the menu, and `/reports` returns *Owner approval required*.
2. **Products → Record stock out** → type part of a product name or SKU, pick it with the arrow keys and Enter → the SALE reference is generated automatically and shown on the receipt; try selling more than is in stock → refused.
3. **Orders → + Create PO** → search supplier and products by name/SKU → it waits for approval; Staff cannot approve.
4. Sign in as **Owner** (`sam`) → approve the PO → **View / Print / Download PDF** the purchase order → **Mark as sent** (confirmation dialog).
5. **Deliveries → Receive items** (only for orders marked as sent) → the table shows current stock and projected stock; enter accepted / damaged / missing (they must add up to the ordered quantity) → confirm. Only accepted units are added; damaged and missing units appear on **Defective / Missing** as "Not stocked".
6. **Defective / Missing → + Log Defect** for an existing product (try issue type **Other** → *Specify issue* is required) → stock is deducted once. Use the **Status** tabs and the **Issue type / Source** filters. Resolve as *Replacement*, *Returned to stock* or *Credit*, or **Write Off**; each has a different, documented stock effect.
7. **Reports** → change the period, filter, **Export report** with an optional *Export purpose* (CSV or Print / Save as PDF); the purpose is saved in the audit log.
8. **Ctrl+K** → search a SKU, PO or incident; the bell lists active alerts.
9. Stop and restart `python run.py` → all records are still there. `python scripts\manage.py check` → reconciliation OK.
