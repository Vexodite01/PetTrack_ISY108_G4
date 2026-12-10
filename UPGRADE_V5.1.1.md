# Upgrade PetTrack V5.1 to V5.1.1 on Windows

Use these steps for the Windows PC already running PetTrack with PostgreSQL 18 and Python 3.14.

1. Stop PetTrack with **Ctrl+C**. Keep your V5.1 project folder and its private `.env`.
2. From the V5.1 folder, back up the existing PetTrack database and confirm that the backup file exists. If `pg_dump` is missing from PATH, add PostgreSQL 18's `bin` directory or use pgAdmin's **Backup** command on the PetTrack database.

   ```powershell
   python scripts\manage.py backup
   ```

3. Extract the new ZIP into a separate folder. Open PowerShell in the extracted `PetTrackV5.1.1` folder. Copy your existing `.env` there locally. Keep the same secret key and database connection settings. Check that the database name still points to the existing PetTrack database.
4. Create or activate the Python environment, install the pinned dependencies, and apply the migration.

   ```powershell
   py -3.14 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   python scripts\init_db.py --skip-create
   python scripts\manage.py check
   ```

   `init_db.py` uses your PostgreSQL administrator login and may prompt for its password. It applies `0004_profile_photos.sql` once and preserves the existing account and transaction rows. If migration or reconciliation fails, keep the app stopped and review the error before continuing.

5. Start PetTrack with `python run.py`. Open your usual local URL and sign in with your existing Owner and Staff accounts. Check an existing order, an existing inventory record, and a report for a known date. In **My Profile**, try adding and removing a test picture.

The ZIP includes the compiled stylesheet and local assets. Node.js is optional for future CSS edits. Keep your backup and old folder during acceptance testing. If you need to return to V5.1, stop V5.1.1 and launch the old code against the same database. The nullable photo column can stay in place, preserving transactions made after the upgrade. To recover from a database failure, restore the backup into a separate PostgreSQL database and verify it before switching the connection.

For automated checks on Windows, install `requirements-dev.txt` and follow the [test database instructions](README.md#9-automated-tests). The tests recreate databases whose names end in `_test`. Demo seeding, development resets, and deployment are separate from this upgrade.
