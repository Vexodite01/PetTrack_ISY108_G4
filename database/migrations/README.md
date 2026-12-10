# Database migrations

`database/schema.sql` is migration **0001** (the V5 baseline). Later changes go here as
numbered SQL files, for example `0002_add_supplier_notes.sql`.

* `python scripts/init_db.py` applies each file once, in name order, and records it in
  `schema_migrations`. Running it again is safe.
* Never edit a migration that has already been applied to the shop database; add a new one.
* Migrations must not drop or rewrite business history (stock_movements, audit_log, ...).
* Back up first: `python scripts/manage.py backup`.

| Migration | Change |
|---|---|
| `0002_usernames` | Adds usernames to existing accounts. |
| `0003_incident_other_issue_type` | Adds support for a named Other incident. |
| `0004_profile_photos` | Adds nullable `users.profile_photo`, bounded to 512 KiB. Existing accounts initially use initials. |
