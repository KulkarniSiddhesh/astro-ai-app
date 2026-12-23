import base64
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
            self._key = base64.urlsafe_b64decode(env_key.encode("ascii"))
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
    """Allowlist only chart facts needed by the model; never forward arbitrary client fields."""
    scalar_fields = {
        "tradition", "ayanamsha", "house_system", "lagna_sign", "navamsa_sign",
        "sun_sign", "moon_sign", "moon_nakshatra", "birth_mahadasha_lord",
        "active_mahadasha", "dasha_year_basis", "mangal_dosha",
        "calculation_engine", "calculation_disclaimer",
    }
    safe = {key: chart_json[key] for key in scalar_fields if key in chart_json}
    planet_fields = {
        "planet", "sign", "degree_in_sign", "longitude", "house",
        "retrograde", "longitude_speed",
    }
    planets = chart_json.get("planets")
    if isinstance(planets, list):
        safe["planets"] = [
            {key: item[key] for key in planet_fields if key in item}
            for item in planets
            if isinstance(item, dict)
        ][:12]
    houses = chart_json.get("houses")
    if isinstance(houses, dict):
        safe["houses"] = {str(key): str(value) for key, value in list(houses.items())[:12]}
    panchang = chart_json.get("daily_panchang")
    if isinstance(panchang, dict):
        panchang_fields = {"tithi", "paksha", "nakshatra", "yoga", "karana", "vara"}
        safe["daily_panchang"] = {
            key: str(panchang[key])[:80] for key in panchang_fields if key in panchang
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
