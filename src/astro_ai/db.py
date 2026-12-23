import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator

DEFAULT_DB_PATH = os.environ.get("ASTRO_DB_PATH", "astro_ai.db")


class Database:
    """Thread-safe SQLite WAL persistence layer (PostgreSQL-ready repository boundary)."""

    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self._init_schema()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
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
                    preferred_timezone TEXT NOT NULL DEFAULT 'UTC',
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
                    otp_code TEXT NOT NULL,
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
                """
            )
