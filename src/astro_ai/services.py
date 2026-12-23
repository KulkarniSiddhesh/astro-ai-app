from datetime import datetime, timezone
from uuid import uuid4

from pydantic import BaseModel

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
    relationship_type: str = "partnership"  # marriage | cofounder | family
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
    """GDPR / India DPDP Act 2023 one-click export and account erasure."""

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
            bookings = [dict(r) for r in conn.execute(
                """SELECT booking_id, user_id, puja_id, puja_name, delivery_mode, guruji_id,
                          guruji_name, temple_location, meeting_url, distance_km, eta_minutes,
                          address, include_samagri, currency, total_amount_minor, payment_provider,
                          scheduled_at_utc, status, payment_status, provider_order_id,
                          provider_payment_id, created_at FROM bookings WHERE user_id = ?""",
                (user_id,),
            ).fetchall()]
            predictions = [dict(r) for r in conn.execute("SELECT * FROM predictions WHERE user_id = ?", (user_id,)).fetchall()]
            habits = [dict(r) for r in conn.execute("SELECT * FROM habits WHERE user_id = ?", (user_id,)).fetchall()]
            profiles = conn.execute(
                "SELECT profile_id, label, encrypted_pii, timezone, tradition, created_at FROM birth_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            guruji = conn.execute("SELECT * FROM gurujis WHERE user_id = ?", (user_id,)).fetchone()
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
            "user": dict(user),
            "birth_profiles": birth_profiles,
            "guruji_profile": dict(guruji) if guruji else None,
            "bookings": bookings,
            "predictions": predictions,
            "habits": habits,
        }

    def delete_user_account(self, user_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
