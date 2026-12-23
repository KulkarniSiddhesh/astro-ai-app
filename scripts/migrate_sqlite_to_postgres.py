#!/usr/bin/env python3
"""Idempotently copy an existing SQLite AstroAI database into migrated PostgreSQL."""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from astro_ai.security import PIIVault

TABLE_ORDER = (
    "users",
    "pujas",
    "birth_profiles",
    "gurujis",
    "bookings",
    "predictions",
    "habits",
    "audit_logs",
    "payment_events",
    "ai_usage",
)


def source_tables(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


def verify_birth_profile_keys(connection: sqlite3.Connection, vault: PIIVault) -> int:
    rows = connection.execute("SELECT user_id, encrypted_pii FROM birth_profiles").fetchall()
    for row in rows:
        vault.decrypt_pii(row["encrypted_pii"], row["user_id"])
    return len(rows)


def copy_table(source: sqlite3.Connection, target, table: str) -> tuple[int, int]:
    source_columns = [row[1] for row in source.execute(f'PRAGMA table_info("{table}")').fetchall()]
    target_rows = target.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
        (table,),
    ).fetchall()
    target_columns = [row["column_name"] for row in target_rows]
    missing = [column for column in source_columns if column not in target_columns]
    if missing:
        raise RuntimeError(f"PostgreSQL table {table} is missing source columns: {', '.join(missing)}")

    if not source_columns:
        return 0, 0
    placeholders = sql.SQL(", ").join(sql.Placeholder() for _ in source_columns)
    columns_sql = sql.SQL(", ").join(sql.Identifier(column) for column in source_columns)
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
        sql.Identifier(table), columns_sql, placeholders
    )
    rows = source.execute(f'SELECT * FROM "{table}"').fetchall()
    batch_size = 500
    inserted = 0
    for offset in range(0, len(rows), batch_size):
        batch = [tuple(row[column] for column in source_columns) for row in rows[offset:offset + batch_size]]
        cursor = target.executemany(statement, batch)
        inserted += max(cursor.rowcount, 0)
    return len(rows), inserted


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=os.environ.get("ASTRO_DB_PATH", "astro_ai.db"))
    parser.add_argument("--apply", action="store_true", help="Commit the import. Without this flag, only validate and report.")
    parser.add_argument("--confirm-production", action="store_true", help="Required when ENV=production.")
    args = parser.parse_args()

    source_path = Path(args.source)
    database_url = os.environ.get("DATABASE_URL")
    if not source_path.is_file():
        parser.error(f"SQLite source database does not exist: {source_path}")
    if not database_url:
        parser.error("DATABASE_URL must point to the migrated PostgreSQL target.")
    if os.environ.get("ENV", "development").lower() == "production" and not args.confirm_production:
        parser.error("Production import requires the explicit --confirm-production flag.")

    source = sqlite3.connect(str(source_path))
    source.row_factory = sqlite3.Row
    target = psycopg.connect(database_url, row_factory=dict_row)
    try:
        tables = source_tables(source)
        required = {"users", "pujas", "birth_profiles", "gurujis", "bookings", "predictions", "habits", "audit_logs"}
        missing = sorted(required - tables)
        if missing:
            raise RuntimeError("SQLite source is missing required tables: " + ", ".join(missing))

        vault = PIIVault()
        pii_profiles = verify_birth_profile_keys(source, vault)
        print(f"PII key verification passed for {pii_profiles} birth profile(s).")

        summaries = []
        for table in TABLE_ORDER:
            if table not in tables:
                continue
            source_count = source.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            target_count = target.execute(
                sql.SQL("SELECT COUNT(*) AS row_count FROM {}").format(sql.Identifier(table))
            ).fetchone()["row_count"]
            summaries.append((table, source_count, target_count))

        print("Pre-import counts (table, SQLite rows, PostgreSQL rows):")
        for item in summaries:
            print(f"  {item[0]}: {item[1]} source / {item[2]} target")

        if args.apply and any(target_count > 0 for _, _, target_count in summaries):
            raise RuntimeError(
                "Target application tables must be empty. Run this before starting the API against PostgreSQL; "
                "for a partial/previous import, recreate an empty target and retry."
            )

        if not args.apply:
            print("Validation only. No rows were written. Re-run with --apply to import.")
            return 0

        results = []
        for table in TABLE_ORDER:
            if table not in tables:
                continue
            source_count, inserted = copy_table(source, target, table)
            results.append((table, source_count, inserted))
        verification = []
        for table, source_count, _inserted in results:
            target_count = target.execute(
                sql.SQL("SELECT COUNT(*) AS row_count FROM {}").format(sql.Identifier(table))
            ).fetchone()["row_count"]
            if target_count != source_count:
                raise RuntimeError(
                    f"Post-import row-count mismatch for {table}: source={source_count}, target={target_count}"
                )
            verification.append((table, source_count, target_count))
        target.commit()

        print("Import committed and row counts verified (table, SQLite rows, PostgreSQL rows):")
        for item in verification:
            print(f"  {item[0]}: {item[1]} source / {item[2]} target")
        print("No SQLite rows were deleted or modified.")
        return 0
    except Exception:
        target.rollback()
        raise
    finally:
        source.close()
        target.close()


if __name__ == "__main__":
    sys.exit(main())
