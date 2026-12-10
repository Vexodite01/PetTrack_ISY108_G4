# PetTrack V5 — Implementation and verification report

> This report describes the **V5** delivery. For V5.1 see `docs/CHANGES_V5.1.md` (what changed) and
> `docs/VERIFICATION_V5.1.md` (what was tested and what still needs testing on the Windows PC).

## 1. What was built

A Flask application that replaces the V3.1 standalone HTML/localStorage prototype. It keeps the V3.1 screens
(markup, Tailwind classes, colours, borders, cards, KPI bars, charts, modals and drawers) and connects every action to PostgreSQL.

```
app.py            application factory: config, blueprints, CSRF, security headers, error pages
config.py / db.py  .env settings; one psycopg connection per request; transaction() helper
routes/           auth, accounts, dashboard, products, orders, deliveries, defects, reports, search (Flask blueprints)
services/         business rules: inventory (the ONLY code that changes stock), procurement, incidents,
                  insights (dashboard/search/alerts), reports, auth, permissions, common (validation, audit)
templates/        base.html (shell rendered once), layouts/fragment.html (HTMX), partials/, components/, pages/, auth/, errors/
static/           css/app.css (compiled Tailwind 3.4.17), js/app.js (page lifecycle, API helper), js/global-search.js,
                  js/pages/*.js (one module per screen), vendor/ (Lucide subset; htmx via fetch_vendor), fonts/ (DM Sans), assets/
database/         schema.sql (migration 0001) and migrations/
scripts/          init_db.py, manage.py (owner/staff/reset/seed/backup/check), seed_demo.py, fetch_vendor.py, reset_dev_db.py
tests/            pytest suite (PostgreSQL) + tests/browser (Playwright)
```

### HTMX navigation
* `base.html` renders the sidebar and header once. One delegated click handler (`static/js/app.js`) sends clicks on internal
  page links — sidebar, dashboard rows, search results, links drawn by page scripts — through `htmx.ajax` into `#page-root`.
  The server returns only the page fragment for HTMX requests (with `HX-Push-Url`, so the address bar and history update)
  and a full document for direct visits, refreshes and history restores (`HX-History-Restore-Request`).
  History snapshots are not stored in localStorage (`historyCacheSize: 0`).
* Each page's modals and drawers live inside its fragment, so they are swapped with the page.
* `PetTrack.page(name, {init(ctx)})` registers each screen's script once. `init` runs after every swap; all listeners go
  through `ctx.on`, which is bound to an AbortController that is aborted before the next swap, so listeners never pile up.
  The page title and active sidebar link are updated after each swap; the header, search and bell stay mounted.
* Expired sessions: HTMX requests get `401` + `HX-Redirect: /login?expired=1` (the login page is never inserted into `<main>`);
  JSON calls get a `401` that app.js turns into the same redirect.
* The iframe router, prefetching and opacity "page-loading" tricks from V3.1 were removed.
* Without `static/vendor/htmx.min.js`, links work as normal links and every feature still works (full page loads).

### Data integrity
* All stock changes go through `services/inventory.apply_movement`, which locks the product row (`SELECT … FOR UPDATE`,
  several products always in id order), checks the new balance is not negative, updates `quantity_in_stock` and writes a
  `stock_movements` row with `balance_after`, the business reference (sale / delivery / incident), user and reason — in the same transaction.
* PostgreSQL also enforces: `quantity_in_stock >= 0`, accepted + damaged + missing = ordered, one receipt per PO,
  one movement per sale/delivery/incident line (partial unique indexes), unique SKU / PO / receipt / issue numbers,
  NUMERIC money, required approval/rejection/sent fields per PO status, and idempotency keys (`client_request_id`) for
  sales, POs, receipts and incidents.
* The application database role cannot DELETE business rows, cannot UPDATE/DELETE the ledger or audit log, and cannot change the schema.

### Security
Werkzeug scrypt password hashes; no plaintext or default passwords in source; session cookie HttpOnly + SameSite=Lax
(Secure via `.env` for HTTPS); 30-minute idle timeout, 7-day Remember me; `session_version` signs out all sessions after password
reset/change or disable; login throttling; CSRF token on every POST/PATCH (form field or `X-CSRFToken` header, also for HTMX);
Content-Security-Policy `script-src 'self'`; parameterized SQL only (search escapes `%`/`_`); generic error messages
(details only in the server log); audit log without passwords or secrets; CSV exports protected against formula injection.

## 2. Original V3.1 issues checked and resolved

| Issue reported in the brief | Found in V3.1? | V5 |
|---|---|---|
| `Manager` instead of `Owner` | Yes (`chk_users_role`) | Roles `Owner` / `Staff` |
| Destructive `DROP TABLE … CASCADE` | Yes, 12 statements | Removed; init is additive and recorded in `schema_migrations` |
| Receiving requires a PO | Yes (`deliveries.po_id NOT NULL`) | `po_id` optional only for the Owner-only direct stock-in, which requires a reason (CHECK) |
| Too few defect statuses/categories | Yes (`Awaiting supplier`, `Resolved`) | Open / Resolved / Written Off; issue types; source; resolution types |
| Existing-inventory defects not supported | Partly | `source = Existing inventory`, deducted once |
| Inconsistent PO/delivery statuses | Yes (no Pending Approval / Rejected) | One lifecycle with transition checks and history |
| Duplicate deductions possible | Yes (no guards) | `stock_deducted` flag + unique movement indexes + row locks |
| Hard-coded `jeolee@pawpetshop.ph`, localStorage auth and business data | Yes (login.html, ~49 localStorage uses) | Removed; no business data or auth in browser storage |
| Fixed dates (Oct 29, 2026) and counts (178+) | Yes | Computed from the database in Asia/Manila time |

## 3. Permission matrix (server-side, `services/permissions.py`)

| Operation | Owner | Staff |
|---|:-:|:-:|
| Dashboard, products, stock monitoring, search, alerts | ✓ | ✓ |
| Add / edit / deactivate products, thresholds; manual stock adjustment | ✓ | – |
| Manage suppliers | ✓ | – |
| Prepare purchase orders | ✓ | ✓ |
| Approve / reject / mark sent | ✓ | – |
| Receive and inspect deliveries (against an approved PO) | ✓ | ✓ |
| Direct stock-in without PO (provisional) | ✓ | – |
| Record stock-out | ✓ | ✓ |
| Log incidents, add follow-ups | ✓ | ✓ |
| Resolve incidents, write off | ✓ | – |
| Reports and report exports (provisional) | ✓ | – |
| Staff accounts (create, approve, disable, reset password) | ✓ | – |

Applied to pages, HTMX fragments, JSON APIs, CSV exports, print view, search shortcuts and notification contents.
Staff can export the product list (the same columns they see on the Products page); management reports are Owner-only.

## 4. Verification

Environment used: Linux sandbox, Python 3.13, **PostgreSQL 16.15** (real server, SCRAM-SHA-256 authentication),
Playwright 1.63 with Chromium, pytest 9.1. **Windows itself was not available**, so the PowerShell commands in the README
were written for Windows but executed here with their Linux equivalents.

### 4.1 Automated tests — executed

`python -m pytest` → **104 passed, 3 skipped, 0 failed** (final run). Browser and concurrency tests were repeated 3 times with the same result.

| File | Passed | Covers |
|---|---:|---|
| test_auth.py | 15 | empty login form, success/failure, unknown email, throttling, logout POST + CSRF, 401 JSON, HTMX 401 + HX-Redirect, idle expiry, Remember me cookie, Request access → Pending Staff (role ignored), Owner creates Staff + forced password change, reset signs out, cannot reset another Owner / disable last Owner, disabled account, weak password |
| test_rbac.py | 31 | Staff gets 403 on every Owner page/API/export/action; shared pages for both roles; sidebar; search shortcuts; notifications; HTMX fragment vs full page, `HX-Push-Url`, `Vary`, history restore; security headers; CSRF on API writes |
| test_inventory.py | 10 | product create + opening balance, duplicate SKU, validation, quantity not editable, adjustment with reason, deactivate, sale + idempotent retry + money totals, insufficient stock, DB rejects negative stock, filters and `%` escaping |
| test_procurement.py | 7 | server-side PO costs, Staff cannot approve, Owner approve/reject, invalid transitions, cannot receive unapproved PO, quantity rule, inspection confirmation, accepted-only stock, damaged/missing incidents not deducted, duplicate receipt refused, all lines required, direct stock-in rules |
| test_defects.py | 7 | inventory defect deducts once, cannot exceed stock, write-off without second deduction, Replacement / Returned to stock / Credit effects, delivery issue cannot return to stock, follow-ups, CSV injection |
| test_reports_search.py | 6 | empty database renders every page, report KPIs equal database values (revenue, COGS, profit, valuation, low stock), all 7 CSV exports + audit, print view, search + wildcard escaping, alerts |
| test_concurrency.py | 4 | two simultaneous sales for scarce stock (one succeeds, one 409), six parallel sales, two simultaneous receipt confirmations (exactly one), sale vs defect race; ledger reconciles each time |
| test_integrity.py | 5 | receipt rolls back completely when its last step fails, sale rolls back if the ledger write fails, repeated incident submission → one record, data persists across a new app instance, database outage → 503 setup page without internal details |
| test_database.py | 11 | app role cannot DELETE/UPDATE ledger, audit or products, DROP or TRUNCATE; reconciliation view detects drift; quantity CHECK; `init_db` re-run is safe; no forbidden strings/credentials in source |
| browser/test_browser.py | 8 | login empty; all six pages load with **no console errors, no failed assets, no iframes**, correct active link; Staff 403 + hidden link; Ctrl+K search from DB + Escape; stock-out through the UI writes a real sale; modals open/close on Products, Orders, Defects, Reports; Reports charts draw from DB; refresh keeps session and query |

**Skipped (not executable here): 3 HTMX browser tests** — shell stays mounted across all six pages, back/forward + no
duplicate listeners after repeated navigation, session expiry during HTMX navigation. They need `static/vendor/htmx.min.js`,
which could not be downloaded (no internet access in the build environment). Run `python scripts/fetch_vendor.py` and
`python -m pytest tests/browser -v` on the Windows PC to execute them. The server side of HTMX (fragments, push URL,
history restore, 401 + HX-Redirect) **is** covered by the executed tests above.

### 4.2 Manual / scripted checks — executed
* Fresh install from nothing: `init_db.py` (role + database + schema + grants) → re-run (no changes) → `seed-demo` → second `seed-demo` refused → `manage.py check` (reconciliation OK).
* `manage.py create-owner` (refuses a second Owner without `--additional`, rejects short passwords), `create-staff` (temporary password), `reset-password`.
* `manage.py backup` → `pg_restore` into a new database → 615 movements restored, reconciliation 0 differences.
* `reset_dev_db.py`: refuses `pettrack_db`; wrong confirmation deletes nothing; correct confirmation + `--seed` rebuilds a `_demo` database; backup option writes a dump.
* Reports CSV/PDF export, Staff accounts flows (add, temporary password shown once, approve, reset) and forced password change, driven in Chromium.
* Visual comparison: all six screens of V3.1 (rendered offline with its own Tailwind 3.4.17 engine) and V5 captured at 1440×900 and compared side by side.
  (images in `docs/visual-comparison/`). Layout, colours, typography, cards, tables, charts and buttons match; differences are the real data, the additions listed in
  ASSUMPTIONS §B, and the corrected sidebar logo. One regression found during this check (page-scoped CSS outranking utility
  classes, which moved the Export icon) was fixed by scoping with `:where()`.

### 4.3 Source-code checks
No `localStorage`/`sessionStorage` use in application JS; no iframe; no `jeolee`/`pawpetshop`; no passwords or secret keys in source
(the test configuration generates a random key per run); all SQL parameterized (dynamic SQL only joins fixed column names / whitelisted filters).

### 4.4 Build-environment disclosures
* **psycopg could not be installed in the sandbox** (no package downloads). Tests and the app ran through a small test-only
  driver shim that speaks the real PostgreSQL wire protocol with psycopg 3's API and placeholder rules. The shim is **not** included.
  The delivered code targets the real `psycopg[binary]==3.2.9` from `requirements.txt`. The first run on Windows with the real
  driver is the remaining confirmation step.
* `static/css/app.css` was compiled with the Tailwind **3.4.17** engine (the same engine V3.1 loaded from the CDN), run in headless
  Chromium because the npm CLI could not be installed. `npm run build:css` uses the CLI of the same version and configuration.
* htmx 2.0.4 and the Dokdo font are fetched by `scripts/fetch_vendor.py` (htmx is checked against its published SHA-384).

## 5. Continuation checklist (on the Windows PC)
1. Follow README §3–§8 (including `fetch_vendor.py`).
2. `python -m pip install -r requirements-dev.txt` and `python -m pytest` — expect all tests to pass with the real psycopg driver.
3. Install Playwright (README §9) and run `python -m pytest tests/browser -v` — the 3 HTMX tests should now run.
4. Walk through the demonstration script (README §16) as Owner and Staff.
5. Confirm the provisional rules in `docs/ASSUMPTIONS.md` with the client and adjust `services/permissions.py` / services as needed.
