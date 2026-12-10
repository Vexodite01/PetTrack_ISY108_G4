# Upgrading an existing PetTrack V5 installation to V5.1

For the PC that **already runs PetTrack V5** with the database `pettrack_db`.
You keep Python, PostgreSQL, the database, every record, every password and your `.env`.
Nothing is deleted, reset or reseeded. Allow about 15 minutes.

What the upgrade changes in the database (two new migrations, applied once each):

| Migration | Change | Existing data |
|---|---|---|
| `0002_usernames.sql` | adds `users.username` (unique, lowercase) and fills it in | Samantha Reyes (Owner) → `sam`, Miguel Dela Cruz (Staff) → `miguel`, others → first name (e.g. `paolo`, `angela`, `joshua`); ids, emails, password hashes, roles and statuses unchanged |
| `0003_incident_other_issue_type.sql` | adds issue type **Other** and `defect_logs.issue_other` | existing incidents unchanged |

Stock quantities, SKUs, purchase orders, deliveries, sales and the stock ledger are not modified.

---

## 1. Stop PetTrack

In the terminal where `python run.py` is running, press **Ctrl+C**.

## 2. Back up the database (do not skip)

In the **old V5 folder**, with its virtual environment active:

```powershell
cd C:\Projects\PetTrackV5
.\.venv\Scripts\Activate.ps1
python scripts\manage.py backup
```

You should see `Backup written to backups\pettrack_YYYYMMDD_HHMM.dump`. Check that the file exists and is not
0 KB. Copy it to a USB drive or cloud folder as well.

No `pg_dump` on PATH? Use pgAdmin instead: right-click **pettrack_db → Backup…** → Format **Custom** → choose a file
name → **Backup**.

*(Optional, recommended once)* prove the backup restores:

```powershell
createdb -U postgres pettrack_restore_check
pg_restore -U postgres --no-owner -d pettrack_restore_check backups\pettrack_YYYYMMDD_HHMM.dump
```

Then delete `pettrack_restore_check` in pgAdmin when you are satisfied.

## 3. Put V5.1 next to V5 (keep V5 until you are happy)

1. Extract `PetTrackV5.1.zip` to a **new** folder, e.g. `C:\Projects\PetTrackV5.1`.
2. Copy your existing **`.env`** from the V5 folder into the new folder (same `SECRET_KEY`, `DB_PASSWORD`, …).
   The zip contains no `.env`, no `.venv` and no backups.
3. Create the virtual environment in the new folder (Python itself is **not** reinstalled):

```powershell
cd C:\Projects\PetTrackV5.1
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

`requirements.txt` keeps `psycopg[binary]==3.2.13` and adds `reportlab==5.0.1` (purchase-order PDF download).
If ReportLab ever fails to install, PetTrack still runs; only the **Download PDF** button is hidden and
**Print / Save as PDF** still works.

## 4. Apply the migrations

```powershell
python scripts\init_db.py --skip-create
```

Type the `postgres` password if asked (or set `DB_ADMIN_PASSWORD` in `.env`). Expected output:

```
PetTrack database setup -> localhost:5432/pettrack_db
  baseline schema already applied
  applied migration 0002_usernames.sql
  applied migration 0003_incident_other_issue_type.sql
  granted least-privilege access to 'pettrack_app' (...)
Done.
```

* Each migration runs inside its own transaction. If one fails, PetTrack prints `FAILED - rolled back`, that file
  changes nothing, and the error is shown. Copy the message and stop here (see section 7).
* Running the command again is safe: it prints only `baseline schema already applied` and the grants.

## 5. Check the database

```powershell
python scripts\manage.py check
```

Expected: `Latest migration: 0003_incident_other_issue_type` and
`Stock reconciliation OK: every product's quantity matches its movement ledger.`

To see every username that was assigned (pgAdmin Query Tool or `psql -U postgres -d pettrack_db`):

```sql
SELECT user_id, full_name, username, email, role, account_status FROM users ORDER BY user_id;
```

## 6. Start V5.1 and sign in

```powershell
python run.py
```

Open http://127.0.0.1:5000 and sign in with the **username** `sam` (or `miguel`) and the **same password as before**.
Email sign-in still works too. The Owner can rename any username under **profile menu → Staff accounts → Username**.

Things that behave differently from V5:

* Approved purchase orders must be **marked as sent** (Owner, with a confirmation) before their delivery can be
  received. Orders that were *Approved* but not sent in V5 stay *Approved*; their status is not rewritten.
  Print or download the PO first, send it, then click **Mark as sent to supplier**.
* New products get their SKU automatically (leave the SKU field empty).
* The sale reference (SALE-…) is always generated automatically.

The browser picks up the new styles automatically (the asset version changed). If a page ever looks
half-styled, press **Ctrl+F5** once.

When everything works for a few days, you may delete the old V5 folder (keep the backup file).

## 7. If something goes wrong (rollback)

* **A migration reported FAILED:** the database is unchanged by that file. Keep using V5 from the old folder
  (`python run.py` there) and send the error message to the developers.
* **You want V5 back after the migrations succeeded:** V5 cannot create accounts in an upgraded database
  (the new username column is required), so return to the backup instead of running V5 against it:

```powershell
createdb -U postgres pettrack_db_v5
pg_restore -U postgres --no-owner -d pettrack_db_v5 backups\pettrack_YYYYMMDD_HHMM.dump
```

  Then in the **old V5 folder's** `.env` set `DB_NAME=pettrack_db_v5`, run `python scripts\init_db.py --skip-create`
  there (re-applies the grants) and start V5. Transactions entered in V5.1 after the backup are not in that copy.

Never delete `pettrack_db` to "start fresh", and never run `scripts\reset_dev_db.py` on it.

## 8. Tests (optional, developers)

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

The tests use their own databases (`pettrack_test`, `pettrack_migration_test`) and never touch `pettrack_db`.
