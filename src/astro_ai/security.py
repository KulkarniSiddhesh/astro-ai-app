import base64
import binascii
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel


class BirthPII(BaseModel):
    full_name: str
    birth_date: str
    birth_time: str
    birth_place: str
    timezone: str
    latitude: float
    longitude: float


class PIIVault:
    """AES-256-GCM envelope encryption vault for sensitive birth PII."""

    def __init__(self, master_key: bytes | None = None) -> None:
        env_key = os.environ.get("PII_MASTER_KEY_B64")
        if master_key is not None:
            self._key = master_key
        elif env_key:
            try:
                self._key = base64.b64decode(env_key.encode("ascii"), altchars=b"-_", validate=True)
            except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
                raise ValueError("PII_MASTER_KEY_B64 must be valid URL-safe base64.") from exc
        else:
            if os.environ.get("ENV", "development").lower() == "production":
                raise RuntimeError("PII_MASTER_KEY_B64 must be configured in production.")
            self._key = AESGCM.generate_key(bit_length=256)
        if len(self._key) != 32:
            raise ValueError("Master key must be 256 bits (32 bytes).")
        self._aesgcm = AESGCM(self._key)

    def encrypt_pii(self, pii: BirthPII, user_id: str) -> str:
        nonce = os.urandom(12)
        payload = pii.model_dump_json().encode("utf-8")
        aad = user_id.encode("utf-8")
        ciphertext = self._aesgcm.encrypt(nonce, payload, aad)
        return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")

    def decrypt_pii(self, token: str, user_id: str) -> BirthPII:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
        nonce, ciphertext = raw[:12], raw[12:]
        aad = user_id.encode("utf-8")
        plaintext = self._aesgcm.decrypt(nonce, ciphertext, aad)
        return BirthPII.model_validate_json(plaintext.decode("utf-8"))


def sanitize_for_llm(chart_json: dict) -> dict:
    """Allowlist and validate only chart facts needed by the model."""
    signs = {
        "Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
        "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces",
    }
    nakshatras = {
        "Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra",
        "Punarvasu", "Pushya", "Ashlesha", "Magha", "Purva Phalguni", "Uttara Phalguni",
        "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha", "Mula",
        "Purva Ashadha", "Uttara Ashadha", "Shravana", "Dhanishta", "Shatabhisha",
        "Purva Bhadrapada", "Uttara Bhadrapada", "Revati",
    }
    dasha_lords = {"Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"}
    safe: dict = {}
    if chart_json.get("tradition") in {"vedic", "western"}:
        safe["tradition"] = chart_json["tradition"]
    if chart_json.get("house_system") in {"Whole Sign", "Placidus", "Equal"}:
        safe["house_system"] = chart_json["house_system"]
    if isinstance(chart_json.get("ayanamsha"), str) and (
        chart_json["ayanamsha"].startswith("Lahiri (") or chart_json["ayanamsha"] == "Tropical (0.0°)"
    ):
        safe["ayanamsha"] = chart_json["ayanamsha"][:40]
    for key in ("lagna_sign", "navamsa_sign", "sun_sign", "moon_sign"):
        if chart_json.get(key) in signs:
            safe[key] = chart_json[key]
    if chart_json.get("moon_nakshatra") in nakshatras:
        safe["moon_nakshatra"] = chart_json["moon_nakshatra"]
    for key in ("birth_mahadasha_lord", "active_mahadasha"):
        if chart_json.get(key) in dasha_lords:
            safe[key] = chart_json[key]
    if isinstance(chart_json.get("mangal_dosha"), bool):
        safe["mangal_dosha"] = chart_json["mangal_dosha"]

    planet_fields = {}
    allowed_planets = {"Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Rahu", "Ketu"}
    planets = chart_json.get("planets")
    if isinstance(planets, list):
        for item in planets[:9]:
            if not isinstance(item, dict) or item.get("planet") not in allowed_planets:
                continue
            name = item["planet"]
            if item.get("sign") not in signs:
                continue
            try:
                degree = float(item.get("degree_in_sign"))
                longitude = float(item.get("longitude"))
                house = int(item.get("house"))
            except (TypeError, ValueError):
                continue
            if not (0 <= degree < 30 and 0 <= longitude < 360 and 1 <= house <= 12):
                continue
            planet_fields[name] = {
                "planet": name,
                "sign": item["sign"],
                "degree_in_sign": round(degree, 4),
                "longitude": round(longitude, 6),
                "house": house,
                "retrograde": bool(item.get("retrograde", False)),
            }
    if planet_fields:
        safe["planets"] = list(planet_fields.values())

    houses = chart_json.get("houses")
    if isinstance(houses, dict):
        safe["houses"] = {
            str(key): value
            for key, value in list(houses.items())[:12]
            if str(key).isdigit() and 1 <= int(key) <= 12 and value in signs
        }
    return safe

def sanitize_user_question(question: str, max_length: int = 2000) -> str:
    """Bound user input and redact common direct identifiers before external LLM calls."""
    import re

    value = "".join(ch for ch in str(question) if ch.isprintable() or ch in "\n\t").strip()
    value = value[:max_length]
    value = re.sub(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[redacted email]", value)
    value = re.sub(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)", "[redacted number]", value)
    value = re.sub(r"https?://\S+", "[redacted link]", value, flags=re.IGNORECASE)
    return value
