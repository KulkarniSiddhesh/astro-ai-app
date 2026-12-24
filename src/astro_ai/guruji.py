import json
import math
import secrets
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from enum import Enum
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, field_validator
from babel.numbers import get_currency_precision

from astro_ai.db import Database
from astro_ai.payments import convert_usd_to_minor, select_provider


_DEV_OTP_HMAC_KEY = secrets.token_bytes(32)


def _booking_otp_digest(booking_id: str, otp: str) -> str:
    configured_key = os.environ.get("OTP_HMAC_SECRET") or os.environ.get("JWT_SECRET_KEY")
    if not configured_key:
        if os.environ.get("ENV", "development").lower() == "production":
            raise RuntimeError("OTP_HMAC_SECRET or JWT_SECRET_KEY must be configured in production.")
        key = _DEV_OTP_HMAC_KEY
    else:
        key = configured_key.encode("utf-8")
    return hmac.new(key, f"{booking_id}:{otp}".encode("utf-8"), hashlib.sha256).hexdigest()


class BookingStatus(str, Enum):
    REQUESTED = "REQUESTED"
    MATCHED = "MATCHED"
    EN_ROUTE = "EN_ROUTE"
    ARRIVED = "ARRIVED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class KYCStatus(str, Enum):
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"


class DeliveryMode(str, Enum):
    IN_PERSON = "IN_PERSON"
    LIVE_VIDEO_EPUJA = "LIVE_VIDEO_EPUJA"
    TEMPLE_SANKALP = "TEMPLE_SANKALP"


class PujaPackage(BaseModel):
    puja_id: str
    name: str
    category: str
    description: str
    duration_minutes: int
    base_price_usd: float
    samagri_kit_usd: float
    supported_modes: list[DeliveryMode]
    temple_options: list[str]
    display_currency: str = "USD"
    display_base_minor: int = 0
    display_samagri_minor: int = 0
    currency_minor_digits: int = 2


SEED_PUJAS: list[dict] = [
    # Home & Property
    {
        "puja_id": "griha_pravesh",
        "name": "Griha Pravesh Puja",
        "category": "Home & Property",
        "description": "Traditional housewarming ceremony for new home entry and auspicious energy.",
        "duration_minutes": 120,
        "base_price_usd": 65.0,
        "samagri_kit_usd": 25.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    {
        "puja_id": "vastushanti",
        "name": "Vastushanti Puja & Havan",
        "category": "Home & Property",
        "description": "Complete spatial harmony and Vastu purification ritual with fire ceremony.",
        "duration_minutes": 150,
        "base_price_usd": 95.0,
        "samagri_kit_usd": 35.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    {
        "puja_id": "bhoomi_pujan",
        "name": "Bhoomi Pujan",
        "category": "Home & Property",
        "description": "Groundbreaking ceremony seeking blessings before construction begins.",
        "duration_minutes": 90,
        "base_price_usd": 55.0,
        "samagri_kit_usd": 20.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    {
        "puja_id": "office_opening",
        "name": "Office & Business Opening Puja",
        "category": "Home & Property",
        "description": "Ganesh-Lakshmi blessing ceremony for new startups, offices, and storefronts.",
        "duration_minutes": 75,
        "base_price_usd": 59.0,
        "samagri_kit_usd": 22.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    {
        "puja_id": "vehicle_puja",
        "name": "New Vehicle Puja",
        "category": "Home & Property",
        "description": "Quick blessing ceremony for safe travels with a new car or motorcycle.",
        "duration_minutes": 30,
        "base_price_usd": 25.0,
        "samagri_kit_usd": 10.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    # Family & Life Milestones
    {
        "puja_id": "satyanarayan",
        "name": "Satyanarayan Puja & Katha",
        "category": "Family & Milestones",
        "description": "Auspicious family harmony and gratitude ritual with full Katha recitation.",
        "duration_minutes": 90,
        "base_price_usd": 45.0,
        "samagri_kit_usd": 18.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA", "TEMPLE_SANKALP"],
        "temple_options": ["Tirupati", "Kashi", "Ujjain"],
    },
    {
        "puja_id": "namakaran",
        "name": "Namakaran (Baby Naming) Ceremony",
        "category": "Family & Milestones",
        "description": "Vedic baby naming ritual aligned with the newborn's Nakshatra.",
        "duration_minutes": 75,
        "base_price_usd": 49.0,
        "samagri_kit_usd": 18.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    {
        "puja_id": "annaprashan",
        "name": "Annaprashan (First Solid Food)",
        "category": "Family & Milestones",
        "description": "Blessing ceremony celebrating an infant's first rice feeding.",
        "duration_minutes": 60,
        "base_price_usd": 39.0,
        "samagri_kit_usd": 15.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    {
        "puja_id": "upanayana",
        "name": "Upanayana (Sacred Thread)",
        "category": "Family & Milestones",
        "description": "Traditional Vedic initiation ceremony marking the start of formal learning.",
        "duration_minutes": 180,
        "base_price_usd": 149.0,
        "samagri_kit_usd": 45.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    {
        "puja_id": "engagement_roka",
        "name": "Engagement / Roka Blessing",
        "category": "Family & Milestones",
        "description": "Family union blessing and Ganesh invocation for engaged couples.",
        "duration_minutes": 60,
        "base_price_usd": 49.0,
        "samagri_kit_usd": 15.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    {
        "puja_id": "vivah_wedding",
        "name": "Vivah (Traditional Wedding) Rituals",
        "category": "Family & Milestones",
        "description": "Complete multi-phase Vedic marriage ceremony with bilingual explanations.",
        "duration_minutes": 240,
        "base_price_usd": 299.0,
        "samagri_kit_usd": 85.0,
        "supported_modes": ["IN_PERSON"],
        "temple_options": [],
    },
    # Health, Peace & Graha Remedies
    {
        "puja_id": "rudrabhishek",
        "name": "Rudrabhishek Puja",
        "category": "Health, Peace & Remedies",
        "description": "Sacred Shiva abhishek for mental clarity, health, and inner peace.",
        "duration_minutes": 75,
        "base_price_usd": 42.0,
        "samagri_kit_usd": 15.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA", "TEMPLE_SANKALP"],
        "temple_options": ["Kashi Vishwanath", "Ujjain Mahakal", "Trimbakeshwar"],
    },
    {
        "puja_id": "maha_mrityunjaya",
        "name": "Maha Mrityunjaya Jaap",
        "category": "Health, Peace & Remedies",
        "description": "Healing mantra recitation for resilience, recovery, and family protection.",
        "duration_minutes": 120,
        "base_price_usd": 79.0,
        "samagri_kit_usd": 20.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA", "TEMPLE_SANKALP"],
        "temple_options": ["Ujjain Mahakal", "Trimbakeshwar", "Haridwar"],
    },
    {
        "puja_id": "navgraha_shanti",
        "name": "Navgraha Shanti Havan",
        "category": "Health, Peace & Remedies",
        "description": "Nine-planet balancing ceremony to harmonize challenging transits or Dashas.",
        "duration_minutes": 120,
        "base_price_usd": 69.0,
        "samagri_kit_usd": 28.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA", "TEMPLE_SANKALP"],
        "temple_options": ["Ujjain", "Kashi", "Nashik"],
    },
    {
        "puja_id": "ganesh_lakshmi",
        "name": "Ganesh & Lakshmi Prosperity Puja",
        "category": "Health, Peace & Remedies",
        "description": "Ceremony for removing obstacles and welcoming abundance (ideal for Diwali/new beginnings).",
        "duration_minutes": 60,
        "base_price_usd": 39.0,
        "samagri_kit_usd": 16.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA", "TEMPLE_SANKALP"],
        "temple_options": ["Siddhivinayak", "Kolhapur", "Kashi"],
    },
    {
        "puja_id": "chandi_path",
        "name": "Chandi / Durga Saptashati Path",
        "category": "Health, Peace & Remedies",
        "description": "Sacred recitation invoking strength, protection, and obstacle removal.",
        "duration_minutes": 150,
        "base_price_usd": 89.0,
        "samagri_kit_usd": 25.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA", "TEMPLE_SANKALP"],
        "temple_options": ["Kashi", "Haridwar", "Ujjain"],
    },
    {
        "puja_id": "sundarkand",
        "name": "Sundarkand / Hanuman Chalisa Path",
        "category": "Health, Peace & Remedies",
        "description": "Uplifting group or family recitation for courage, focus, and protection.",
        "duration_minutes": 90,
        "base_price_usd": 35.0,
        "samagri_kit_usd": 12.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA"],
        "temple_options": [],
    },
    # Ancestral & Temple Sankalp
    {
        "puja_id": "shraddha_tarpan",
        "name": "Shraddha / Pitru Paksha & Tarpan",
        "category": "Ancestral & Temple Sankalp",
        "description": "Respectful ancestral gratitude ritual performed in-person, live, or at sacred ghats.",
        "duration_minutes": 90,
        "base_price_usd": 59.0,
        "samagri_kit_usd": 20.0,
        "supported_modes": ["IN_PERSON", "LIVE_VIDEO_EPUJA", "TEMPLE_SANKALP"],
        "temple_options": ["Gaya", "Kashi", "Haridwar", "Nashik"],
    },
]


class GurujiRegisterRequest(BaseModel):
    name: str
    phone: str
    country: str
    city: str
    timezone: str
    languages: list[str]
    specialties: list[str]
    offers_video_epuja: bool = True
    vedic_cert_id: str
    latitude: float
    longitude: float

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("timezone must be a valid IANA timezone.") from exc
        return value


class GurujiProfile(BaseModel):
    guruji_id: str
    user_id: str
    name: str
    phone: str
    country: str
    city: str
    timezone: str
    languages: list[str]
    specialties: list[str]
    offers_video_epuja: bool
    vedic_cert_id: str
    kyc_status: KYCStatus
    rating: float
    completed_pujas: int
    latitude: float
    longitude: float
    available: bool


class PublicGurujiProfile(BaseModel):
    """Minimal public profile; never expose direct contact details or exact coordinates."""
    guruji_id: str
    name: str
    country: str
    city: str
    timezone: str
    languages: list[str]
    specialties: list[str]
    offers_video_epuja: bool
    kyc_status: KYCStatus
    rating: float
    completed_pujas: int


class NearbyGurujiResult(BaseModel):
    guruji: PublicGurujiProfile
    distance_km: float
    eta_minutes: int


class PujaBookingRequest(BaseModel):
    puja_id: str
    delivery_mode: DeliveryMode = DeliveryMode.LIVE_VIDEO_EPUJA
    currency: str = "USD"
    latitude: float = 0.0
    longitude: float = 0.0
    address: str
    temple_location: str | None = None
    include_samagri: bool = False
    preferred_language: str | None = None
    scheduled_at_utc: str | None = None


class PujaBooking(BaseModel):
    booking_id: str
    user_id: str
    puja_id: str
    puja_name: str
    delivery_mode: DeliveryMode
    guruji_id: str | None
    guruji_name: str | None
    temple_location: str | None
    meeting_url: str | None
    distance_km: float | None
    eta_minutes: int | None
    address: str
    include_samagri: bool
    currency: str
    total_amount_minor: int
    payment_provider: str
    scheduled_at_utc: str
    status: BookingStatus
    payment_status: str
    customer_otp: str | None = None


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(d_lon / 2) ** 2
    )
    return round(2 * r * math.asin(math.sqrt(a)), 2)


def _row_to_guruji(row) -> GurujiProfile:
    return GurujiProfile(
        guruji_id=row["guruji_id"],
        user_id=row["user_id"],
        name=row["name"],
        phone=row["phone"],
        country=row["country"],
        city=row["city"],
        timezone=row["timezone"],
        languages=json.loads(row["languages_json"]),
        specialties=json.loads(row["specialties_json"]),
        offers_video_epuja=bool(row["offers_video_epuja"]),
        vedic_cert_id=row["vedic_cert_id"],
        kyc_status=KYCStatus(row["kyc_status"]),
        rating=row["rating"],
        completed_pujas=row["completed_pujas"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        available=bool(row["available"]),
    )


def _row_to_booking(row) -> PujaBooking:
    return PujaBooking(
        booking_id=row["booking_id"],
        user_id=row["user_id"],
        puja_id=row["puja_id"],
        puja_name=row["puja_name"],
        delivery_mode=DeliveryMode(row["delivery_mode"]),
        guruji_id=row["guruji_id"],
        guruji_name=row["guruji_name"],
        temple_location=row["temple_location"],
        meeting_url=row["meeting_url"],
        distance_km=row["distance_km"],
        eta_minutes=row["eta_minutes"],
        address=row["address"],
        include_samagri=bool(row["include_samagri"]),
        currency=row["currency"],
        total_amount_minor=row["total_amount_minor"],
        payment_provider=row["payment_provider"],
        scheduled_at_utc=row["scheduled_at_utc"],
        status=BookingStatus(row["status"]),
        payment_status=row["payment_status"],
        customer_otp=None,
    )


class GurujiDispatchEngine:
    """Global database-backed Puja catalog, Guruji KYC onboarding, In-Person + E-Puja + Temple Sankalp dispatch."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._seed_catalog()

    def _seed_catalog(self) -> None:
        with self._db.connection() as conn:
            for p in SEED_PUJAS:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO pujas (
                        puja_id, name, category, description, duration_minutes,
                        base_price_usd, samagri_kit_usd, supported_modes_json, temple_options_json, active
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (
                        p["puja_id"],
                        p["name"],
                        p["category"],
                        p["description"],
                        p["duration_minutes"],
                        p["base_price_usd"],
                        p["samagri_kit_usd"],
                        json.dumps(p["supported_modes"]),
                        json.dumps(p["temple_options"]),
                    ),
                )

    def list_catalog(
        self,
        currency: str = "USD",
        category: str | None = None,
        delivery_mode: DeliveryMode | None = None,
    ) -> list[PujaPackage]:
        cur = currency.upper()
        with self._db.connection() as conn:
            rows = conn.execute("SELECT * FROM pujas WHERE active = 1 ORDER BY category, name").fetchall()

        results: list[PujaPackage] = []
        for r in rows:
            modes = [DeliveryMode(m) for m in json.loads(r["supported_modes_json"])]
            if category and r["category"].lower() != category.lower():
                continue
            if delivery_mode and delivery_mode not in modes:
                continue
            results.append(
                PujaPackage(
                    puja_id=r["puja_id"],
                    name=r["name"],
                    category=r["category"],
                    description=r["description"],
                    duration_minutes=r["duration_minutes"],
                    base_price_usd=r["base_price_usd"],
                    samagri_kit_usd=r["samagri_kit_usd"],
                    supported_modes=modes,
                    temple_options=json.loads(r["temple_options_json"]),
                    display_currency=cur,
                    display_base_minor=convert_usd_to_minor(r["base_price_usd"], cur),
                    display_samagri_minor=convert_usd_to_minor(r["samagri_kit_usd"], cur),
                    currency_minor_digits=get_currency_precision(cur),
                )
            )
        return results

    def register_guruji(self, user_id: str, req: GurujiRegisterRequest) -> GurujiProfile:
        guruji_id = f"g-{uuid4().hex[:8]}"
        with self._db.connection() as conn:
            existing = conn.execute(
                "SELECT guruji_id FROM gurujis WHERE user_id = ?", (user_id,)
            ).fetchone()
            if existing:
                raise FileExistsError("User already has a registered Guruji profile.")
            conn.execute(
                """
                INSERT INTO gurujis (
                    guruji_id, user_id, name, phone, country, city, timezone,
                    languages_json, specialties_json, offers_video_epuja, vedic_cert_id,
                    kyc_status, rating, completed_pujas, latitude, longitude, available
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 5.0, 0, ?, ?, 1)
                """,
                (
                    guruji_id,
                    user_id,
                    req.name,
                    req.phone,
                    req.country,
                    req.city,
                    req.timezone,
                    json.dumps(req.languages),
                    json.dumps(req.specialties),
                    1 if req.offers_video_epuja else 0,
                    req.vedic_cert_id,
                    KYCStatus.PENDING.value,
                    req.latitude,
                    req.longitude,
                ),
            )
            conn.execute("UPDATE users SET role = 'guruji' WHERE user_id = ?", (user_id,))
            row = conn.execute("SELECT * FROM gurujis WHERE guruji_id = ?", (guruji_id,)).fetchone()
        return _row_to_guruji(row)

    def list_gurujis(self, kyc_status: KYCStatus | None = None) -> list[GurujiProfile]:
        with self._db.connection() as conn:
            if kyc_status:
                rows = conn.execute(
                    "SELECT * FROM gurujis WHERE kyc_status = ?", (kyc_status.value,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM gurujis").fetchall()
        return [_row_to_guruji(r) for r in rows]

    def review_kyc(self, guruji_id: str, status: KYCStatus, admin_user_id: str) -> GurujiProfile:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM gurujis WHERE guruji_id = ?", (guruji_id,)).fetchone()
            if not row:
                raise KeyError(f"Guruji {guruji_id} not found")
            conn.execute(
                "UPDATE gurujis SET kyc_status = ? WHERE guruji_id = ?",
                (status.value, guruji_id),
            )
            conn.execute(
                "INSERT INTO audit_logs (log_id, actor_user_id, action, target_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(uuid4()), admin_user_id, f"KYC_{status.value}", guruji_id, datetime.now(timezone.utc).isoformat()),
            )
            updated = conn.execute("SELECT * FROM gurujis WHERE guruji_id = ?", (guruji_id,)).fetchone()
        return _row_to_guruji(updated)

    def set_availability(self, user_id: str, available: bool) -> GurujiProfile:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM gurujis WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                raise KeyError("Guruji profile not found for user")
            conn.execute(
                "UPDATE gurujis SET available = ? WHERE user_id = ?",
                (1 if available else 0, user_id),
            )
            updated = conn.execute("SELECT * FROM gurujis WHERE user_id = ?", (user_id,)).fetchone()
        return _row_to_guruji(updated)

    def find_nearby(
        self,
        latitude: float,
        longitude: float,
        puja_id: str,
        preferred_language: str | None = None,
        delivery_mode: DeliveryMode = DeliveryMode.IN_PERSON,
    ) -> list[NearbyGurujiResult]:
        with self._db.connection() as conn:
            puja = conn.execute("SELECT puja_id FROM pujas WHERE puja_id = ?", (puja_id,)).fetchone()
            if not puja:
                raise KeyError(f"Unknown puja_id: {puja_id}")
            rows = conn.execute(
                "SELECT * FROM gurujis WHERE kyc_status = 'VERIFIED' AND available = 1"
            ).fetchall()

        matches: list[NearbyGurujiResult] = []
        for row in rows:
            g = _row_to_guruji(row)
            if puja_id not in g.specialties:
                continue
            if delivery_mode == DeliveryMode.LIVE_VIDEO_EPUJA and not g.offers_video_epuja:
                continue
            if preferred_language and preferred_language not in g.languages:
                continue
            dist = _haversine_km(latitude, longitude, g.latitude, g.longitude)
            eta = 5 if delivery_mode != DeliveryMode.IN_PERSON else max(10, int(round(dist * 4.5)) + 5)
            matches.append(NearbyGurujiResult(
                guruji=PublicGurujiProfile(
                    guruji_id=g.guruji_id, name=g.name, country=g.country, city=g.city,
                    timezone=g.timezone, languages=g.languages, specialties=g.specialties,
                    offers_video_epuja=g.offers_video_epuja, kyc_status=g.kyc_status,
                    rating=g.rating, completed_pujas=g.completed_pujas,
                ),
                distance_km=dist,
                eta_minutes=eta,
            ))

        if delivery_mode == DeliveryMode.IN_PERSON:
            matches.sort(key=lambda m: (m.distance_km, -m.guruji.rating))
        else:
            matches.sort(key=lambda m: (-m.guruji.rating, m.distance_km))
        return matches

    def create_booking(self, user_id: str, req: PujaBookingRequest) -> PujaBooking:
        currency = req.currency.upper()
        provider = select_provider(currency)
        with self._db.connection() as conn:
            puja = conn.execute("SELECT * FROM pujas WHERE puja_id = ?", (req.puja_id,)).fetchone()
        if not puja:
            raise KeyError(f"Unknown puja_id: {req.puja_id}")

        supported_modes = [DeliveryMode(m) for m in json.loads(puja["supported_modes_json"])]
        if req.delivery_mode not in supported_modes:
            raise ValueError(f"{puja['name']} does not support {req.delivery_mode.value}.")

        total_usd = float(puja["base_price_usd"]) + (
            float(puja["samagri_kit_usd"]) if (req.include_samagri and req.delivery_mode == DeliveryMode.IN_PERSON) else 0.0
        )
        amount_minor = convert_usd_to_minor(total_usd, currency)

        booking_id = str(uuid4())
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        if req.scheduled_at_utc:
            try:
                scheduled_dt = datetime.fromisoformat(req.scheduled_at_utc.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("scheduled_at_utc must be an ISO-8601 timestamp.") from exc
            if scheduled_dt.tzinfo is None:
                raise ValueError("scheduled_at_utc must include a timezone offset.")
            scheduled_dt = scheduled_dt.astimezone(timezone.utc)
            if scheduled_dt < now_dt - timedelta(minutes=5) or scheduled_dt > now_dt + timedelta(days=90):
                raise ValueError("Booking time must be within the next 90 days.")
        else:
            scheduled_dt = now_dt
        scheduled = scheduled_dt.isoformat()
        otp = None if req.delivery_mode == DeliveryMode.TEMPLE_SANKALP else f"{secrets.randbelow(900000) + 100000}"
        otp_hash = _booking_otp_digest(booking_id, otp) if otp else None
        otp_expires_at = max(now_dt + timedelta(hours=24), scheduled_dt + timedelta(hours=2)).isoformat() if otp else None

        guruji_id = None
        guruji_name = None
        dist_km = None
        eta_min = None
        meeting_url = None
        temple_loc = req.temple_location

        if req.delivery_mode == DeliveryMode.TEMPLE_SANKALP:
            options = json.loads(puja["temple_options_json"])
            temple_loc = temple_loc or (options[0] if options else None)
            if not temple_loc:
                raise ValueError("A verified temple location must be selected before requesting Temple Sankalp.")
            # A real temple proof/meeting integration is not available in this pilot.
            meeting_url = None
            status = BookingStatus.REQUESTED
        else:
            candidates = self.find_nearby(
                req.latitude,
                req.longitude,
                req.puja_id,
                req.preferred_language,
                req.delivery_mode,
            )
            if not candidates:
                raise LookupError(f"No verified Guruji available for {req.delivery_mode.value}.")
            best = candidates[0]
            guruji_id = best.guruji.guruji_id
            guruji_name = best.guruji.name
            dist_km = best.distance_km if req.delivery_mode == DeliveryMode.IN_PERSON else 0.0
            eta_min = best.eta_minutes
            # Meeting links must be provisioned by an actual video provider.
            meeting_url = None
            status = BookingStatus.MATCHED

        with self._db.connection() as conn:
            if guruji_id and req.delivery_mode == DeliveryMode.IN_PERSON:
                reserved = conn.execute(
                    "UPDATE gurujis SET available = 0 WHERE guruji_id = ? AND available = 1 AND kyc_status = 'VERIFIED'",
                    (guruji_id,),
                )
                if reserved.rowcount != 1:
                    raise LookupError("The selected Guruji was just booked. Please retry to find another available provider.")
            conn.execute(
                """
                INSERT INTO bookings (
                    booking_id, user_id, puja_id, puja_name, delivery_mode,
                    guruji_id, guruji_name, temple_location, meeting_url,
                    distance_km, eta_minutes, address, include_samagri,
                    currency, total_amount_minor, payment_provider,
                    scheduled_at_utc, status, otp_code, otp_hash, otp_expires_at, otp_verified_at, payment_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,  '', ?, ?, NULL, 'PENDING', ?)
                """,
                (
                    booking_id,
                    user_id,
                    puja["puja_id"],
                    puja["name"],
                    req.delivery_mode.value,
                    guruji_id,
                    guruji_name,
                    temple_loc,
                    meeting_url,
                    dist_km,
                    eta_min,
                    req.address,
                    1 if req.include_samagri else 0,
                    currency,
                    amount_minor,
                    provider.value,
                    scheduled,
                    status.value,
                    otp_hash,
                    otp_expires_at,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)).fetchone()
        booking = _row_to_booking(row)
        return booking.model_copy(update={"customer_otp": otp})

    def update_status(
        self, booking_id: str, new_status: BookingStatus, actor_user_id: str, actor_role: str
    ) -> PujaBooking:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)).fetchone()
            if not row:
                raise KeyError(f"Booking {booking_id} not found")

            is_admin = actor_role == "admin"
            is_customer = row["user_id"] == actor_user_id
            guruji = conn.execute(
                "SELECT guruji_id FROM gurujis WHERE user_id = ?", (actor_user_id,)
            ).fetchone()
            is_assigned_guruji = bool(guruji and guruji["guruji_id"] == row["guruji_id"])
            if not (is_admin or is_customer or is_assigned_guruji):
                raise PermissionError("You are not authorized to update this booking.")

            current = BookingStatus(row["status"])
            if is_customer and not is_admin and new_status != BookingStatus.CANCELLED:
                raise PermissionError("Customers may only request booking cancellation.")
            if is_customer and not is_admin and new_status == BookingStatus.CANCELLED and row["payment_status"] == "PAID":
                raise PermissionError("Paid bookings require a supported refund workflow before cancellation.")
            if is_assigned_guruji and not is_admin and new_status not in {BookingStatus.EN_ROUTE, BookingStatus.COMPLETED}:
                raise PermissionError("Guruji may only update assigned booking progress.")
            allowed = {
                BookingStatus.REQUESTED: {BookingStatus.MATCHED, BookingStatus.CANCELLED},
                BookingStatus.MATCHED: {BookingStatus.EN_ROUTE, BookingStatus.CANCELLED},
                BookingStatus.EN_ROUTE: {BookingStatus.ARRIVED, BookingStatus.CANCELLED},
                BookingStatus.ARRIVED: {BookingStatus.COMPLETED, BookingStatus.CANCELLED},
                BookingStatus.COMPLETED: set(),
                BookingStatus.CANCELLED: set(),
            }
            if new_status not in allowed[current] and not (is_admin and new_status == current):
                raise ValueError(f"Invalid booking transition: {current.value} -> {new_status.value}")

            conn.execute("UPDATE bookings SET status = ? WHERE booking_id = ?", (new_status.value, booking_id))
            if new_status in {BookingStatus.COMPLETED, BookingStatus.CANCELLED} and row["guruji_id"]:
                conn.execute("UPDATE gurujis SET available = 1 WHERE guruji_id = ?", (row["guruji_id"],))
            updated = conn.execute("SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)).fetchone()
        return _row_to_booking(updated)

    def verify_otp_and_start(
        self, booking_id: str, otp_code: str, actor_user_id: str
    ) -> PujaBooking:
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)).fetchone()
            if not row:
                raise KeyError(f"Booking {booking_id} not found")
            guruji = conn.execute(
                "SELECT guruji_id FROM gurujis WHERE user_id = ?", (actor_user_id,)
            ).fetchone()
            if not guruji or guruji["guruji_id"] != row["guruji_id"]:
                raise PermissionError("Only the assigned Guruji can verify this booking OTP.")
            if row["payment_status"] != "PAID":
                raise ValueError("Booking payment must be confirmed before OTP verification.")
            if row["status"] not in {BookingStatus.MATCHED.value, BookingStatus.EN_ROUTE.value}:
                raise ValueError("Booking is not in a state that accepts arrival verification.")
            stored_hash = row["otp_hash"] if "otp_hash" in row.keys() else None
            legacy_code = row["otp_code"]
            if not stored_hash and not legacy_code:
                raise ValueError("No active verification code exists for this booking.")
            expiry = row["otp_expires_at"] if "otp_expires_at" in row.keys() else None
            if expiry and datetime.fromisoformat(expiry) < datetime.now(timezone.utc):
                raise ValueError("The booking verification code has expired.")
            if stored_hash:
                candidate_hash = _booking_otp_digest(booking_id, otp_code)
                valid = secrets.compare_digest(str(stored_hash), candidate_hash)
            else:
                valid = secrets.compare_digest(str(legacy_code), str(otp_code))
            if not valid:
                raise ValueError("Invalid doorstep OTP code.")
            verified_at = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE bookings SET status = ?, otp_code = '', otp_hash = NULL, otp_verified_at = ? WHERE booking_id = ?",
                (BookingStatus.ARRIVED.value, verified_at, booking_id),
            )
            updated = conn.execute("SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)).fetchone()
        return _row_to_booking(updated)
