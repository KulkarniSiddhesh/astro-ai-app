# SQLite to PostgreSQL migration runbook

This procedure copies existing AstroAI application data from SQLite into a fresh PostgreSQL database. It is intentionally separate from Alembic schema migration.

## Preconditions

1. Schedule a maintenance window and stop all API writers.
2. Take a verified backup of the SQLite database file.
3. Create a **fresh, empty** PostgreSQL database.
4. Set `DATABASE_URL` to that PostgreSQL target and run `alembic upgrade head`.
5. Set `PII_MASTER_KEY_B64` to the exact same persistent key used by the SQLite installation. The migration script decrypts every source birth profile before importing; a mismatch aborts the migration.
6. Set `ASTRO_DB_PATH` or pass `--source` to the backed-up SQLite file.

## Dry run

```bash
export DATABASE_URL='postgresql://astro:...@host:5432/astro_ai'
export PII_MASTER_KEY_B64='...same key as source...'
PYTHONPATH=src python scripts/migrate_sqlite_to_postgres.py --source /secure/backup/astro_ai.db
```

The default is validation-only. It verifies required source tables, the PII encryption key, target schema and pre-import row counts. It writes nothing.

## Apply

For a non-production environment:

```bash
PYTHONPATH=src python scripts/migrate_sqlite_to_postgres.py --source /secure/backup/astro_ai.db --apply
```

For production, set `ENV=production` and explicitly add `--confirm-production`:

```bash
PYTHONPATH=src python scripts/migrate_sqlite_to_postgres.py --source /secure/backup/astro_ai.db --apply --confirm-production
```

The script:
- Imports parent tables before dependent tables.
- Uses parameterized statements and `ON CONFLICT DO NOTHING`.
- Requires target application tables to be empty.
- Verifies every imported table's row count before committing.
- Never deletes or modifies the SQLite source.

If an import is interrupted or the target is no longer empty, recreate a fresh target database and repeat the process after verifying the source backup. Do not try to merge partially migrated data manually.

## Cutover

1. Keep the API stopped until import verification passes.
2. Run smoke tests against PostgreSQL: registration/login, birth-profile save/read/export/delete, Guruji registration, booking creation, payment order creation and webhook reconciliation.
3. Verify encrypted birth profiles can still be decrypted after an API restart.
4. Run backup and restore validation.
5. Switch deployment configuration to the PostgreSQL `DATABASE_URL`.
6. Retain the SQLite backup read-only for the agreed rollback period.

This runbook has not been executed against a production database. Do not switch live traffic until the dry run, import, smoke tests and restore test have been completed.
