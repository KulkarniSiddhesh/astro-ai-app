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
    """Strip all PII fields before sending chart context to external LLM APIs."""
    blocked_keys = {
        "full_name", "email", "phone", "birth_place",
        "latitude", "longitude", "address", "user_id",
    }
    return {k: v for k, v in chart_json.items() if k not in blocked_keys}
