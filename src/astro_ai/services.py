from datetime import datetime, timezone
from uuid import uuid4
import hashlib

from pydantic import BaseModel, Field

from astro_ai.db import Database
from astro_ai.ephemeris import AstrologyChart, ZODIAC_SIGNS
from astro_ai.security import BirthPII, PIIVault


class HabitItem(BaseModel):
    habit_id: str
    user_id: str
    title: str
    planet_focus: str
    target_days: int
    completed_days: int
    last_checkin_date: str | None = None


class CreateHabitRequest(BaseModel):
    title: str
    planet_focus: str
    target_days: int = 21


class SynastryRequest(BaseModel):
    relationship_type: str = Field(default="partnership", min_length=1, max_length=32)
    person_a: AstrologyChart
    person_b: AstrologyChart


class SynastryResult(BaseModel):
    relationship_type: str
    compatibility_score: int
    harmony_summary: str
    strengths: list[str]
    watchouts: list[str]


class HabitTrackerService:
    """21/40-day non-fear-mongering remedy & mindfulness streak tracker."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def create_habit(self, user_id: str, req: CreateHabitRequest) -> HabitItem:
        hid = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO habits (habit_id, user_id, title, planet_focus, target_days, completed_days, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (hid, user_id, req.title, req.planet_focus, req.target_days, now),
            )
        return HabitItem(
            habit_id=hid,
            user_id=user_id,
            title=req.title,
            planet_focus=req.planet_focus,
            target_days=req.target_days,
            completed_days=0,
        )

    def checkin(self, habit_id: str, user_id: str) -> HabitItem:
        today = datetime.now(timezone.utc).date().isoformat()
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM habits WHERE habit_id = ? AND user_id = ?", (habit_id, user_id)
            ).fetchone()
            if not row:
                raise KeyError(f"Habit {habit_id} not found")
            new_count = int(row["completed_days"])
            if row["last_checkin_date"] != today and new_count < int(row["target_days"]):
                new_count += 1
            conn.execute(
                "UPDATE habits SET completed_days = ?, last_checkin_date = ? WHERE habit_id = ?",
                (new_count, today, habit_id),
            )
            updated = conn.execute("SELECT * FROM habits WHERE habit_id = ?", (habit_id,)).fetchone()
        return HabitItem(
            habit_id=updated["habit_id"],
            user_id=updated["user_id"],
            title=updated["title"],
            planet_focus=updated["planet_focus"],
            target_days=updated["target_days"],
            completed_days=updated["completed_days"],
            last_checkin_date=updated["last_checkin_date"],
        )

    def list_habits(self, user_id: str) -> list[HabitItem]:
        with self._db.connection() as conn:
            rows = conn.execute("SELECT * FROM habits WHERE user_id = ?", (user_id,)).fetchall()
        return [
            HabitItem(
                habit_id=r["habit_id"],
                user_id=r["user_id"],
                title=r["title"],
                planet_focus=r["planet_focus"],
                target_days=r["target_days"],
                completed_days=r["completed_days"],
                last_checkin_date=r["last_checkin_date"],
            )
            for r in rows
        ]


def compute_synastry(req: SynastryRequest) -> SynastryResult:
    """Multi-person compatibility analysis for marriage, co-founders, and family."""
    moon_a = ZODIAC_SIGNS.index(req.person_a.moon_sign)
    moon_b = ZODIAC_SIGNS.index(req.person_b.moon_sign)
    lagna_a = ZODIAC_SIGNS.index(req.person_a.lagna_sign)
    lagna_b = ZODIAC_SIGNS.index(req.person_b.lagna_sign)

    moon_diff = (moon_b - moon_a) % 12
    lagna_diff = (lagna_b - lagna_a) % 12

    score = 62
    strengths: list[str] = []
    watchouts: list[str] = []

    if moon_diff in {0, 4, 8}:
        score += 20
        strengths.append("Emotional rhythm and communication flow naturally (trine Moon signs).")
    elif moon_diff in {2, 10}:
        score += 12
        strengths.append("Constructive day-to-day adaptability and shared curiosity.")
    else:
        watchouts.append("Different emotional pacing — align expectations explicitly before major decisions.")

    if lagna_diff in {0, 4, 6, 8}:
        score += 14
        strengths.append("Complementary life direction and outward collaboration style.")
    else:
        score += 4
        watchouts.append("Distinct working rhythms; divide ownership cleanly.")

    score = min(98, score)
    summary = (
        f"Strong {req.relationship_type} alignment ({score}/100)"
        if score >= 80
        else f"Balanced {req.relationship_type} potential ({score}/100) with mindful communication."
    )
    return SynastryResult(
        relationship_type=req.relationship_type,
        compatibility_score=score,
        harmony_summary=summary,
        strengths=strengths or ["Shared opportunity for mutual growth."],
        watchouts=watchouts or ["Maintain regular check-ins during intense transit periods."],
    )


def build_muhurat_ics(title: str, date_yyyymmdd: str, start_hhmm: str, end_hhmm: str, description: str) -> str:
    """Generate RFC 5545 .ics calendar invite for Google / Apple Calendar Muhurat sync."""
    uid = f"{uuid4()}@astroai.global"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dt_start = f"{date_yyyymmdd}T{start_hhmm.replace(':', '')}00Z"
    dt_end = f"{date_yyyymmdd}T{end_hhmm.replace(':', '')}00Z"
    return "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//AstroAI Global//Muhurat Sync//EN",
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{dt_start}",
            f"DTEND:{dt_end}",
            f"SUMMARY:{title}",
            f"DESCRIPTION:{description}",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )


class BirthProfileService:
    """Encrypted birth-profile persistence (wires AES-256-GCM PIIVault into DB)."""

    def __init__(self, db: Database, vault: PIIVault) -> None:
        self._db = db
        self._vault = vault

    def save_profile(self, user_id: str, label: str, pii: BirthPII, tradition: str = "vedic") -> str:
        profile_id = str(uuid4())
        encrypted = self._vault.encrypt_pii(pii, user_id)
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connection() as conn:
            conn.execute(
                """
                INSERT INTO birth_profiles (profile_id, user_id, label, encrypted_pii, timezone, tradition, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (profile_id, user_id, label, encrypted, pii.timezone, tradition, now),
            )
        return profile_id

    def get_profile(self, user_id: str, profile_id: str) -> BirthPII:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT encrypted_pii FROM birth_profiles WHERE profile_id = ? AND user_id = ?",
                (profile_id, user_id),
            ).fetchone()
        if not row:
            raise KeyError("Birth profile not found")
        return self._vault.decrypt_pii(row["encrypted_pii"], user_id)


class PrivacyService:
    """Data export and erasure with minimal, non-identifying financial/audit retention."""

    def __init__(self, db: Database, vault: PIIVault) -> None:
        self._db = db
        self._vault = vault

    def export_user_data(self, user_id: str) -> dict:
        with self._db.connection() as conn:
            user = conn.execute(
                "SELECT user_id, email, full_name, role, preferred_currency, preferred_timezone, preferred_language, created_at FROM users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not user:
                raise KeyError("User not found")
            bookings = [dict(row) for row in conn.execute(
                """SELECT booking_id, user_id, puja_id, puja_name, delivery_mode, guruji_id,
                          guruji_name, temple_location, meeting_url, distance_km, eta_minutes,
                          address, include_samagri, currency, total_amount_minor, payment_provider,
                          scheduled_at_utc, status, payment_status, provider_order_id,
                          provider_payment_id, created_at FROM bookings WHERE user_id = ?""",
                (user_id,),
            ).fetchall()]
            booking_ids = [row["booking_id"] for row in bookings]
            predictions = [dict(row) for row in conn.execute(
                "SELECT * FROM predictions WHERE user_id = ?", (user_id,)
            ).fetchall()]
            habits = [dict(row) for row in conn.execute(
                "SELECT * FROM habits WHERE user_id = ?", (user_id,)
            ).fetchall()]
            profiles = conn.execute(
                "SELECT profile_id, label, encrypted_pii, timezone, tradition, created_at FROM birth_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            guruji = conn.execute("SELECT * FROM gurujis WHERE user_id = ?", (user_id,)).fetchone()
            account_activity = [dict(row) for row in conn.execute(
                "SELECT action, target_id, created_at FROM audit_logs WHERE actor_user_id = ? ORDER BY created_at",
                (user_id,),
            ).fetchall()]
            ai_usage = [dict(row) for row in conn.execute(
                "SELECT usage_date, request_count, created_at FROM ai_usage WHERE user_id = ? ORDER BY usage_date",
                (user_id,),
            ).fetchall()]
            payment_events = []
            if booking_ids:
                placeholders = ",".join("?" for _ in booking_ids)
                payment_events = [dict(row) for row in conn.execute(
                    f"""SELECT provider, provider_event_id, event_type, booking_id, received_at, payload_sha256
                        FROM payment_events WHERE booking_id IN ({placeholders}) ORDER BY received_at""",
                    tuple(booking_ids),
                ).fetchall()]

        birth_profiles = [
            {
                "profile_id": row["profile_id"],
                "label": row["label"],
                "birth_data": self._vault.decrypt_pii(row["encrypted_pii"], user_id).model_dump(),
                "timezone": row["timezone"],
                "tradition": row["tradition"],
                "created_at": row["created_at"],
            }
            for row in profiles
        ]
        return {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "user": dict(user),
            "birth_profiles": birth_profiles,
            "guruji_profile": dict(guruji) if guruji else None,
            "bookings": bookings,
            "predictions": predictions,
            "habits": habits,
            "account_activity": account_activity,
            "ai_usage": ai_usage,
            "payment_events": payment_events,
        }

    def delete_user_account(self, user_id: str) -> None:
        """Erase user-owned records; retain only unlinked payment/audit evidence."""
        with self._db.connection() as conn:
            user = conn.execute("SELECT email FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not user:
                raise KeyError("User not found")
            booking_ids = [
                row["booking_id"] for row in conn.execute(
                    "SELECT booking_id FROM bookings WHERE user_id = ?", (user_id,)
                ).fetchall()
            ]

            # Retain provider reconciliation hashes, but remove their link to the erased account.
            if booking_ids:
                placeholders = ",".join("?" for _ in booking_ids)
                conn.execute(
                    f"UPDATE payment_events SET booking_id = NULL WHERE booking_id IN ({placeholders})",
                    tuple(booking_ids),
                )
                for booking_id in booking_ids:
                    conn.execute("UPDATE audit_logs SET target_id = NULL WHERE target_id = ?", (booking_id,))

            # Retain the audit event but remove its actor/target identifiers.
            conn.execute("UPDATE audit_logs SET actor_user_id = NULL WHERE actor_user_id = ?", (user_id,))
            conn.execute("UPDATE audit_logs SET target_id = NULL WHERE target_id = ?", (user_id,))

            # Remove hashed rate-limit buckets associated with this account.
            email_key = str(user["email"]).strip().lower()
            identifiers = [
                f"login:{email_key}",
                f"register:{email_key}",
                *[f"otp:{user_id}:{booking_id}" for booking_id in booking_ids],
            ]
            for identifier in identifiers:
                rate_key = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
                conn.execute("DELETE FROM api_rate_limits WHERE rate_key = ?", (rate_key,))

            # FK cascades erase birth profiles, Guruji profile, bookings, predictions,
            # habits and AI usage. Payment/audit rows above are intentionally unlinked.
            conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
            conn.execute(
                "INSERT INTO audit_logs (log_id, actor_user_id, action, target_id, created_at) VALUES (?, NULL, ?, NULL, ?)",
                (str(uuid4()), "user_account_erased", datetime.now(timezone.utc).isoformat()),
            )

