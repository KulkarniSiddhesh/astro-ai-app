import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

from astro_ai.db import Database


class UserRole(str, Enum):
    SEEKER = "seeker"
    GURUJI = "guruji"
    ADMIN = "admin"


class TokenUser(BaseModel):
    user_id: str
    email: str
    full_name: str
    role: UserRole
    preferred_currency: str = "USD"
    preferred_timezone: str
    preferred_language: str = "English"
    session_id: str | None = Field(default=None, exclude=True)


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=256)
    preferred_currency: str = Field(default="USD", min_length=3, max_length=3)
    preferred_timezone: str = Field(min_length=1, max_length=128)
    preferred_language: str = Field(default="English", min_length=1, max_length=64)

    @field_validator("preferred_timezone")
    @classmethod
    def validate_preferred_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("preferred_timezone must be a valid IANA timezone.") from exc
        return value


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: TokenUser


def _load_jwt_secret() -> str:
    configured = os.environ.get("JWT_SECRET_KEY")
    if configured:
        return configured
    if os.environ.get("ENV", "development").lower() == "production":
        raise RuntimeError("JWT_SECRET_KEY must be set in production.")
    # Ephemeral cryptographically random secret for local dev/testing (never static hardcoded)
    return secrets.token_urlsafe(48)


_SECRET_KEY = _load_jwt_secret()
_security_scheme = HTTPBearer(auto_error=False)


PASSWORD_HASH_ITERATIONS = 600_000
LEGACY_PASSWORD_HASH_ITERATIONS = 100_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), PASSWORD_HASH_ITERATIONS
    )
    return f"{salt}${PASSWORD_HASH_ITERATIONS}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        parts = stored_hash.split("$")
        if len(parts) == 3:
            salt, iterations_text, expected_hex = parts
            iterations = int(iterations_text)
            if iterations < LEGACY_PASSWORD_HASH_ITERATIONS or iterations > 2_000_000:
                return False
        elif len(parts) == 2:
            # Verify existing records and transparently upgrade on the next password change.
            salt, expected_hex = parts
            iterations = LEGACY_PASSWORD_HASH_ITERATIONS
        else:
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations
        )
        return hmac.compare_digest(dk.hex(), expected_hex)
    except (ValueError, TypeError):
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + padding).encode("ascii"))


def create_access_token(user: TokenUser, ttl_seconds: int = 3600) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    payload_dict = {
        "sub": user.user_id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.value,
        "cur": user.preferred_currency,
        "tz": user.preferred_timezone,
        "lang": user.preferred_language,
        "sid": user.session_id,
        "exp": int(time.time()) + ttl_seconds,
    }
    payload = _b64url_encode(json.dumps(payload_dict).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(_SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> TokenUser:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid JWT format")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(_SECRET_KEY.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(_b64url_decode(sig_b64), expected_sig):
        raise ValueError("Invalid token signature")
    payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    if payload.get("exp", 0) < int(time.time()):
        raise ValueError("Token expired")
    return TokenUser(
        user_id=payload["sub"],
        email=payload["email"],
        full_name=payload["full_name"],
        role=UserRole(payload["role"]),
        preferred_currency=payload.get("cur", "USD"),
        preferred_timezone=payload.get("tz"),
        preferred_language=payload.get("lang", "English"),
        session_id=payload.get("sid"),
    )


class AuthService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _create_session_response(self, user: TokenUser) -> AuthResponse:
        session_id = str(uuid4())
        now = datetime.now(timezone.utc)
        expires_at = now.timestamp() + 3600
        with self._db.connection() as conn:
            conn.execute(
                "INSERT INTO auth_sessions (session_id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (session_id, user.user_id, now.isoformat(), datetime.fromtimestamp(expires_at, timezone.utc).isoformat()),
            )
        session_user = user.model_copy(update={"session_id": session_id})
        return AuthResponse(access_token=create_access_token(session_user), user=user)

    def revoke_session(self, user_id: str, session_id: str) -> None:
        with self._db.connection() as conn:
            conn.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE session_id = ? AND user_id = ? AND revoked_at IS NULL",
                (datetime.now(timezone.utc).isoformat(), session_id, user_id),
            )

    def revoke_all_sessions(self, user_id: str) -> int:
        with self._db.connection() as conn:
            result = conn.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (datetime.now(timezone.utc).isoformat(), user_id),
            )
            return result.rowcount

    def register(self, req: RegisterRequest) -> AuthResponse:
        email = req.email.strip().lower()
        if "@" not in email or "." not in email.split("@")[-1]:
            raise ValueError("Valid email address is required.")
        if len(req.password) < 8:
            raise ValueError("Password must be at least 8 characters.")
        user_id = str(uuid4())
        pw_hash = hash_password(req.password)
        now = datetime.now(timezone.utc).isoformat()
        # Security fix: Public registration NEVER grants 'admin'. Always starts as 'seeker'.
        assigned_role = UserRole.SEEKER
        with self._db.connection() as conn:
            existing = conn.execute("SELECT user_id FROM users WHERE email = ?", (email,)).fetchone()
            if existing:
                raise FileExistsError("Email is already registered.")
            conn.execute(
                """
                INSERT INTO users (
                    user_id, email, full_name, password_hash, role,
                    preferred_currency, preferred_timezone, preferred_language, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    email,
                    req.full_name.strip(),
                    pw_hash,
                    assigned_role.value,
                    req.preferred_currency.upper(),
                    req.preferred_timezone,
                    req.preferred_language,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO audit_logs (log_id, actor_user_id, action, target_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(uuid4()), user_id, "USER_REGISTERED", user_id, now),
            )
        user = TokenUser(
            user_id=user_id,
            email=email,
            full_name=req.full_name.strip(),
            role=assigned_role,
            preferred_currency=req.preferred_currency.upper(),
            preferred_timezone=req.preferred_timezone,
            preferred_language=req.preferred_language,
        )
        return self._create_session_response(user)

    def promote_to_admin(self, email: str) -> TokenUser:
        """Internal server-side bootstrap helper (never exposed as a public endpoint)."""
        norm_email = email.strip().lower()
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (norm_email,)).fetchone()
            if not row:
                raise KeyError(f"User {norm_email} not found")
            conn.execute("UPDATE users SET role = 'admin' WHERE user_id = ?", (row["user_id"],))
            conn.execute(
                "INSERT INTO audit_logs (log_id, actor_user_id, action, target_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(uuid4()), row["user_id"], "ADMIN_PROMOTED", row["user_id"], datetime.now(timezone.utc).isoformat()),
            )
        return TokenUser(
            user_id=row["user_id"],
            email=row["email"],
            full_name=row["full_name"],
            role=UserRole.ADMIN,
            preferred_currency=row["preferred_currency"],
            preferred_timezone=row["preferred_timezone"],
            preferred_language=row["preferred_language"],
        )

    def verify_user_password(self, user_id: str, password: str) -> bool:
        """Verify a fresh password challenge for a sensitive account action."""
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT password_hash FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return bool(row and verify_password(password, row["password_hash"]))

    def create_password_reset(self, email: str) -> tuple[str, str] | None:
        """Create a short-lived opaque reset token; only its SHA-256 digest is persisted."""
        normalized = email.strip().lower()
        with self._db.connection() as conn:
            row = conn.execute("SELECT user_id FROM users WHERE email = ?", (normalized,)).fetchone()
            if not row:
                return None
            now = datetime.now(timezone.utc)
            token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            conn.execute(
                "UPDATE password_reset_tokens SET consumed_at = ? WHERE user_id = ? AND consumed_at IS NULL",
                (now.isoformat(), row["user_id"]),
            )
            conn.execute(
                "INSERT INTO password_reset_tokens (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (token_hash, row["user_id"], now.isoformat(), datetime.fromtimestamp(now.timestamp() + 1800, timezone.utc).isoformat()),
            )
            return token, normalized

    def reset_password(self, token: str, new_password: str) -> bool:
        """Consume a one-time reset token and revoke all existing sessions atomically."""
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc).isoformat()
        new_hash = hash_password(new_password)
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT user_id FROM password_reset_tokens WHERE token_hash = ? AND consumed_at IS NULL AND expires_at > ?",
                (token_hash, now),
            ).fetchone()
            if not row:
                return False
            updated = conn.execute(
                "UPDATE password_reset_tokens SET consumed_at = ? WHERE token_hash = ? AND consumed_at IS NULL AND expires_at > ?",
                (now, token_hash, now),
            )
            if updated.rowcount != 1:
                return False
            conn.execute("UPDATE users SET password_hash = ? WHERE user_id = ?", (new_hash, row["user_id"]))
            conn.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (now, row["user_id"]),
            )
            conn.execute(
                "INSERT INTO audit_logs (log_id, actor_user_id, action, target_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(uuid4()), row["user_id"], "PASSWORD_RESET_COMPLETED", row["user_id"], now),
            )
            return True

    def create_email_verification(self, user_id: str) -> str | None:
        """Issue a 24-hour, single-use email verification token; store only its digest."""
        with self._db.connection() as conn:
            row = conn.execute("SELECT email_verified_at FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if not row or row["email_verified_at"]:
                return None
            now = datetime.now(timezone.utc)
            token = secrets.token_urlsafe(32)
            digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
            conn.execute(
                "UPDATE email_verification_tokens SET consumed_at = ? WHERE user_id = ? AND consumed_at IS NULL",
                (now.isoformat(), user_id),
            )
            conn.execute(
                "INSERT INTO email_verification_tokens (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (digest, user_id, now.isoformat(), datetime.fromtimestamp(now.timestamp() + 86400, timezone.utc).isoformat()),
            )
            return token

    def verify_email(self, token: str) -> bool:
        """Atomically consume a valid token and verify only the token owner's email."""
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc).isoformat()
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT user_id FROM email_verification_tokens WHERE token_hash = ? AND consumed_at IS NULL AND expires_at > ?",
                (digest, now),
            ).fetchone()
            if not row:
                return False
            result = conn.execute(
                "UPDATE email_verification_tokens SET consumed_at = ? WHERE token_hash = ? AND consumed_at IS NULL AND expires_at > ?",
                (now, digest, now),
            )
            if result.rowcount != 1:
                return False
            conn.execute("UPDATE users SET email_verified_at = ? WHERE user_id = ? AND email_verified_at IS NULL", (now, row["user_id"]))
            conn.execute(
                "INSERT INTO audit_logs (log_id, actor_user_id, action, target_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(uuid4()), row["user_id"], "EMAIL_VERIFIED", row["user_id"], now),
            )
            return True

    def login(self, req: LoginRequest) -> AuthResponse:
        email = req.email.strip().lower()
        with self._db.connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not row or not verify_password(req.password, row["password_hash"]):
            raise PermissionError("Invalid email or password.")
        user = TokenUser(
            user_id=row["user_id"],
            email=row["email"],
            full_name=row["full_name"],
            role=UserRole(row["role"]),
            preferred_currency=row["preferred_currency"],
            preferred_timezone=row["preferred_timezone"],
            preferred_language=row["preferred_language"],
        )
        return self._create_session_response(user)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_security_scheme),
) -> TokenUser:
    if not creds:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        return decode_access_token(creds.credentials)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


def require_role(*allowed_roles: UserRole):
    def _checker(user: TokenUser = Depends(get_current_user)) -> TokenUser:
        if user.role not in allowed_roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
        return user

    return _checker


def create_current_user_dependency(db: Database):
    """Resolve identity and authorization claims from the current database record.

    This invalidates access immediately after account deletion and prevents stale
    JWT role claims from retaining privileges after a role change.
    """
    def _current_user(
        creds: HTTPAuthorizationCredentials | None = Depends(_security_scheme),
    ) -> TokenUser:
        if not creds:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
        try:
            token_user = decode_access_token(creds.credentials)
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token") from exc
        if not token_user.session_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is no longer valid")
        with db.connection() as conn:
            session = conn.execute(
                "SELECT session_id FROM auth_sessions WHERE session_id = ? AND user_id = ? AND revoked_at IS NULL AND expires_at > ?",
                (token_user.session_id, token_user.user_id, datetime.now(timezone.utc).isoformat()),
            ).fetchone()
            if not session:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is no longer valid")
            row = conn.execute(
                "SELECT user_id, email, full_name, role, preferred_currency, preferred_timezone, preferred_language FROM users WHERE user_id = ?",
                (token_user.user_id,),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is no longer active")
        return TokenUser(
            user_id=row["user_id"],
            email=row["email"],
            full_name=row["full_name"],
            role=UserRole(row["role"]),
            preferred_currency=row["preferred_currency"],
            preferred_timezone=row["preferred_timezone"],
            preferred_language=row["preferred_language"],
            session_id=token_user.session_id,
        )
    return _current_user
