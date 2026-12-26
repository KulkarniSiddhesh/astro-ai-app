import os
import re
import sqlite3
from contextlib import contextmanager
from typing import Iterator

DEFAULT_DB_PATH = os.environ.get("ASTRO_DB_PATH", "astro_ai.db")


class _PostgresConnection:
    """Small DB-API compatibility adapter for the existing parameterized SQL layer."""

    def __init__(self, connection) -> None:
        self._connection = connection

    def execute(self, statement: str, parameters=()):
        sql = statement
        if re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO", sql, flags=re.IGNORECASE):
            sql = re.sub(
                r"INSERT\s+OR\s+IGNORE\s+INTO",
                "INSERT INTO",
                sql,
                count=1,
                flags=re.IGNORECASE,
            )
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        sql = sql.replace("?", "%s")
        return self._connection.execute(sql, parameters)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


class Database:
    """SQLite for local/tests; PostgreSQL for deployed environments."""

    def __init__(self, db_path: str | None = None) -> None:
        self.database_url = os.environ.get("DATABASE_URL") if db_path is None else None
        self.is_postgres = bool(self.database_url)
        self.db_path = db_path or DEFAULT_DB_PATH
        if not self.is_postgres and db_path is None and os.environ.get("ENV", "development").lower() == "production":
            raise RuntimeError("DATABASE_URL must be configured in production.")
        if self.is_postgres:
            self._validate_postgres_connection()
        else:
            self._init_schema()

    def _validate_postgres_connection(self) -> None:
        try:
            import psycopg
            from psycopg.rows import dict_row

            with psycopg.connect(self.database_url, row_factory=dict_row) as conn:
                conn.execute("SELECT 1")
        except Exception as exc:
            raise RuntimeError("Unable to connect to PostgreSQL using DATABASE_URL.") from exc

    @contextmanager
    def connection(self) -> Iterator:
        if self.is_postgres:
            import psycopg
            from psycopg.rows import dict_row

            conn = psycopg.connect(self.database_url, row_factory=dict_row)
            adapter = _PostgresConnection(conn)
            try:
                yield adapter
                adapter.commit()
            except Exception:
                adapter.rollback()
                raise
            finally:
                adapter.close()
            return

        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            booking_columns = {row["name"] for row in conn.execute("PRAGMA table_info(bookings)").fetchall()}
            for column in ("otp_hash", "otp_expires_at", "otp_verified_at"):
                if column not in booking_columns:
                    conn.execute(f"ALTER TABLE bookings ADD COLUMN {column} TEXT")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    full_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('seeker', 'guruji', 'admin')),
                    preferred_currency TEXT NOT NULL DEFAULT 'USD',
                    preferred_timezone TEXT NOT NULL,
                    preferred_language TEXT NOT NULL DEFAULT 'English',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS birth_profiles (
                    profile_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    encrypted_pii TEXT NOT NULL,
                    timezone TEXT NOT NULL,
                    tradition TEXT NOT NULL DEFAULT 'vedic',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS pujas (
                    puja_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    description TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL,
                    base_price_usd REAL NOT NULL,
                    samagri_kit_usd REAL NOT NULL,
                    supported_modes_json TEXT NOT NULL,
                    temple_options_json TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS gurujis (
                    guruji_id TEXT PRIMARY KEY,
                    user_id TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    country TEXT NOT NULL,
                    city TEXT NOT NULL,
                    timezone TEXT NOT NULL,
                    languages_json TEXT NOT NULL,
                    specialties_json TEXT NOT NULL,
                    offers_video_epuja INTEGER NOT NULL DEFAULT 1,
                    vedic_cert_id TEXT NOT NULL,
                    kyc_status TEXT NOT NULL CHECK(kyc_status IN ('PENDING', 'VERIFIED', 'REJECTED')),
                    rating REAL NOT NULL DEFAULT 5.0,
                    completed_pujas INTEGER NOT NULL DEFAULT 0,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    available INTEGER NOT NULL DEFAULT 1,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS bookings (
                    booking_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    puja_id TEXT NOT NULL,
                    puja_name TEXT NOT NULL,
                    delivery_mode TEXT NOT NULL,
                    guruji_id TEXT,
                    guruji_name TEXT,
                    temple_location TEXT,
                    meeting_url TEXT,
                    distance_km REAL,
                    eta_minutes INTEGER,
                    address TEXT NOT NULL,
                    include_samagri INTEGER NOT NULL,
                    currency TEXT NOT NULL,
                    total_amount_minor INTEGER NOT NULL,
                    payment_provider TEXT NOT NULL,
                    scheduled_at_utc TEXT NOT NULL,
                    status TEXT NOT NULL,
                    otp_code TEXT NOT NULL DEFAULT '',
                    otp_hash TEXT,
                    otp_expires_at TEXT,
                    otp_verified_at TEXT,
                    payment_status TEXT NOT NULL DEFAULT 'PENDING',
                    provider_order_id TEXT,
                    provider_payment_id TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE,
                    FOREIGN KEY(puja_id) REFERENCES pujas(puja_id)
                );

                CREATE TABLE IF NOT EXISTS predictions (
                    prediction_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    statement TEXT NOT NULL,
                    outcome_accurate INTEGER,
                    user_notes TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS habits (
                    habit_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    planet_focus TEXT NOT NULL,
                    target_days INTEGER NOT NULL,
                    completed_days INTEGER NOT NULL DEFAULT 0,
                    last_checkin_date TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS audit_logs (
                    log_id TEXT PRIMARY KEY,
                    actor_user_id TEXT,
                    action TEXT NOT NULL,
                    target_id TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS payment_events (
                    event_pk TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    provider_event_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    booking_id TEXT,
                    received_at TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    UNIQUE(provider, provider_event_id)
                );

                CREATE TABLE IF NOT EXISTS ai_usage (
                    user_id TEXT NOT NULL,
                    usage_date TEXT NOT NULL,
                    request_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(user_id, usage_date),
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS api_rate_limits (
                    rate_key TEXT NOT NULL,
                    window_start INTEGER NOT NULL,
                    request_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(rate_key, window_start)
                );

                CREATE TABLE IF NOT EXISTS password_reset_tokens (\n                    token_hash TEXT PRIMARY KEY,\n                    user_id TEXT NOT NULL,\n                    created_at TEXT NOT NULL,\n                    expires_at TEXT NOT NULL,\n                    consumed_at TEXT,\n                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE\n                );\n\n                CREATE TABLE IF NOT EXISTS auth_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS ix_auth_sessions_user_active
                    ON auth_sessions(user_id, revoked_at, expires_at);
                """
            )
            user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "email_verified_at" not in user_columns:
                conn.execute("ALTER TABLE users ADD COLUMN email_verified_at TEXT")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS email_verification_tokens (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    consumed_at TEXT,
                    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS ix_email_verification_tokens_user_active ON email_verification_tokens(user_id, consumed_at, expires_at)")
            # SQLite databases created by earlier app versions need additive OTP columns.
            booking_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(bookings)").fetchall()
            }
            for column in ("otp_hash", "otp_expires_at", "otp_verified_at"):
                if column not in booking_columns:
                    conn.execute(f"ALTER TABLE bookings ADD COLUMN {column} TEXT")
