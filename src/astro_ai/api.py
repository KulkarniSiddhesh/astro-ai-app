import os
import hashlib
import ipaddress
import logging
import smtplib
from email.message import EmailMessage
import re
import time
import threading
from uuid import uuid4
from pathlib import Path
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
import httpx
from timezonefinder import TimezoneFinder
from pydantic import BaseModel, Field


class AccountDeletionRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)

from astro_ai.db import Database
from astro_ai.observability import configure_logging, configure_tracing
from astro_ai.auth import (
    AuthResponse,
    AuthService,
    LoginRequest,
    RegisterRequest,
    TokenUser,
    UserRole,
    create_current_user_dependency,
)
from astro_ai.ephemeris import AstrologyChart, ChartRequest, generate_chart
from astro_ai.ai_orchestrator import AIResponse, GroundedAIOrchestrator
from astro_ai.journal import PredictionEntry, PredictionJournal
from astro_ai.guruji import (
    BookingStatus,
    DeliveryMode,
    GurujiDispatchEngine,
    GurujiProfile,
    GurujiRegisterRequest,
    KYCStatus,
    NearbyGurujiResult,
    PujaBooking,
    PujaBookingRequest,
    PujaPackage,
)
from astro_ai.payments import (
    CreateOrderRequest,
    get_fx_rates,
    PaymentGateway,
    PaymentOrderResponse,
    PaymentProvider,
    VerifyPaymentRequest,
)
from astro_ai.security import BirthPII, PIIVault
from astro_ai.novel_engine import (
    BirthTimeRectificationRequest,
    BirthTimeRectificationResponse,
    CalibrationRequest,
    CalibrationResponse,
    ConsensusVectorResponse,
    DecisionWindowRequest,
    DecisionWindowResponse,
    ProofOfRitualCertificate,
    ProofOfRitualRequest,
    compute_bayesian_calibration,
    compute_cross_tradition_consensus,
    generate_proof_of_ritual,
    rectify_birth_time,
    simulate_decision_windows,
)
from astro_ai.services import (
    BirthProfileService,
    CreateHabitRequest,
    HabitItem,
    HabitTrackerService,
    PrivacyService,
    SynastryRequest,
    SynastryResult,
    build_muhurat_ics,
    compute_synastry,
)


def create_app(db_path: str | None = None) -> FastAPI:
    db = Database(db_path=db_path) if db_path else Database()
    auth_service = AuthService(db)
    journal = PredictionJournal(db)
    guruji_engine = GurujiDispatchEngine(db)
    payment_gateway = PaymentGateway(db)
    orchestrator = GroundedAIOrchestrator.from_env()
    vault = PIIVault()
    profile_service = BirthProfileService(db, vault)
    habit_service = HabitTrackerService(db)
    privacy_service = PrivacyService(db, vault)

    # In Docker, the package is installed into site-packages, so paths
    # relative to __file__ no longer point at the repository's web directory.
    # Allow the image to provide an explicit, stable frontend asset location.
    web_root = Path(
        os.environ.get(
            "ASTROAI_WEB_DIR",
            str(Path(__file__).resolve().parents[2] / "web"),
        )
    ).resolve()
    web_index = web_root / "index.html"
    location_cache: dict[str, tuple[float, list[dict]]] = {}
    location_cache_lock = threading.Lock()
    location_last_upstream_request = 0.0
    timezone_finder = TimezoneFinder()
    marketplace_booking_enabled = os.environ.get(
        "MARKETPLACE_BOOKING_ENABLED",
        "0" if os.environ.get("ENV", "development").lower() == "production" else "1",
    ) == "1"

    configure_logging()
    production_mode = os.environ.get("ENV", "development").lower() == "production"
    application = FastAPI(
        title="AstroAI Global + Guruji & E-Puja Platform",
        version="2.0.0",
        docs_url=None if production_mode else "/docs",
        redoc_url=None if production_mode else "/redoc",
        openapi_url=None if production_mode else "/openapi.json",
    )
    http_logger = logging.getLogger("astroai.http")

    @application.middleware("http")
    async def request_observability(request: Request, call_next):
        candidate = request.headers.get("x-request-id", "")
        request_id = candidate if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", candidate) else str(uuid4())
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            route = request.scope.get("route")
            http_logger.error(
                "http_request_failed",
                extra={
                    "request_id": request_id,
                    "http_method": request.method,
                    "http_route": getattr(route, "path", "unmatched"),
                    "status_code": 500,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    "exception_type": type(exc).__name__,
                },
            )
            raise

        route = request.scope.get("route")
        http_logger.info(
            "http_request_complete",
            extra={
                "request_id": request_id,
                "http_method": request.method,
                "http_route": getattr(route, "path", "unmatched"),
                "status_code": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(self)")
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"
        return response
    current_user = create_current_user_dependency(db)
    ai_daily_request_limit = max(1, int(os.environ.get("AI_DAILY_REQUEST_LIMIT", "20")))
    ai_ask_ip_limit = max(1, int(os.environ.get("AI_ASK_IP_LIMIT", "30")))
    ai_ask_ip_window = max(60, int(os.environ.get("AI_ASK_IP_WINDOW_SECONDS", "60")))
    auth_login_limit = max(1, int(os.environ.get("AUTH_LOGIN_LIMIT", "10")))
    auth_login_window = max(60, int(os.environ.get("AUTH_LOGIN_WINDOW_SECONDS", "900")))
    auth_login_ip_limit = max(1, int(os.environ.get("AUTH_LOGIN_IP_LIMIT", "30")))
    auth_login_ip_window = max(60, int(os.environ.get("AUTH_LOGIN_IP_WINDOW_SECONDS", "900")))
    auth_register_limit = max(1, int(os.environ.get("AUTH_REGISTER_LIMIT", "5")))
    auth_register_window = max(60, int(os.environ.get("AUTH_REGISTER_WINDOW_SECONDS", "3600")))
    auth_register_ip_limit = max(1, int(os.environ.get("AUTH_REGISTER_IP_LIMIT", "10")))
    auth_register_ip_window = max(60, int(os.environ.get("AUTH_REGISTER_IP_WINDOW_SECONDS", "3600")))
    otp_verify_limit = max(1, int(os.environ.get("OTP_VERIFY_LIMIT", "5")))
    otp_verify_window = max(60, int(os.environ.get("OTP_VERIFY_WINDOW_SECONDS", "900")))
    public_compute_limit = max(1, int(os.environ.get("PUBLIC_COMPUTE_LIMIT", "20")))
    public_compute_window = max(60, int(os.environ.get("PUBLIC_COMPUTE_WINDOW_SECONDS", "60")))
    trusted_proxy_networks = []
    for configured_network in os.environ.get("TRUSTED_PROXY_CIDRS", "").split(","):
        candidate = configured_network.strip()
        if not candidate:
            continue
        try:
            trusted_proxy_networks.append(ipaddress.ip_network(candidate, strict=False))
        except ValueError as exc:
            raise RuntimeError(f"Invalid TRUSTED_PROXY_CIDRS entry: {candidate}") from exc

    def request_client_ip(request: Request) -> str:
        """Use forwarding headers only when the direct peer is a trusted proxy."""
        peer = request.client.host if request.client else None
        if not peer:
            return "unknown"
        try:
            peer_ip = ipaddress.ip_address(peer)
        except ValueError:
            return "unknown"
        if not any(peer_ip in network for network in trusted_proxy_networks):
            return str(peer_ip)
        forwarded = request.headers.get("x-forwarded-for", "")
        chain = []
        if forwarded:
            for raw_ip in forwarded.split(","):
                try:
                    chain.append(ipaddress.ip_address(raw_ip.strip()))
                except ValueError:
                    return str(peer_ip)
        for address in reversed(chain):
            if not any(address in network for network in trusted_proxy_networks):
                return str(address)
        return str(chain[0]) if chain else str(peer_ip)

    def consume_rate_limit(identifier: str, limit: int, window_seconds: int) -> tuple[str, int]:
        now = int(time.time())
        window_start = (now // window_seconds) * window_seconds
        rate_key = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
        created_at = datetime.now(timezone.utc).isoformat()
        with db.connection() as conn:
            conn.execute("DELETE FROM api_rate_limits WHERE window_start < ?", (now - 86400,))
            conn.execute(
                "INSERT OR IGNORE INTO api_rate_limits (rate_key, window_start, request_count, created_at) VALUES (?, ?, 0, ?)",
                (rate_key, window_start, created_at),
            )
            updated = conn.execute(
                "UPDATE api_rate_limits SET request_count = request_count + 1 WHERE rate_key = ? AND window_start = ? AND request_count < ?",
                (rate_key, window_start, limit),
            )
            allowed = updated.rowcount == 1
        if not allowed:
            retry_after = max(1, window_start + window_seconds - now)
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please wait before trying again.",
                headers={"Retry-After": str(retry_after)},
            )
        return rate_key, window_start

    def enforce_public_compute_limit(request: Request, endpoint: str) -> None:
        client_ip = request_client_ip(request)
        consume_rate_limit(f"public-compute:{endpoint}:{client_ip}", public_compute_limit, public_compute_window)

    def clear_rate_limit(rate_key: str, window_start: int) -> None:
        with db.connection() as conn:
            conn.execute(
                "DELETE FROM api_rate_limits WHERE rate_key = ? AND window_start = ?",
                (rate_key, window_start),
            )

    def consume_ai_quota(user_id: str) -> None:
        usage_date = datetime.now(timezone.utc).date().isoformat()
        created_at = datetime.now(timezone.utc).isoformat()
        with db.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO ai_usage (user_id, usage_date, request_count, created_at) VALUES (?, ?, 0, ?)",
                (user_id, usage_date, created_at),
            )
            updated = conn.execute(
                "UPDATE ai_usage SET request_count = request_count + 1 WHERE user_id = ? AND usage_date = ? AND request_count < ?",
                (user_id, usage_date, ai_daily_request_limit),
            )
            allowed = updated.rowcount == 1
        if not allowed:
            raise HTTPException(status_code=429, detail="Daily AI question limit reached. Please try again tomorrow.")

    def require_current_role(*allowed_roles: UserRole):
        def _checker(user: TokenUser = Depends(current_user)) -> TokenUser:
            if user.role not in allowed_roles:
                raise HTTPException(status_code=403, detail="Insufficient permissions")
            return user
        return _checker

    class PasswordResetRequest(BaseModel):
        email: str = Field(min_length=3, max_length=320)

    class PasswordResetCompleteRequest(BaseModel):
        token: str = Field(min_length=20, max_length=256)
        new_password: str = Field(min_length=8, max_length=256)

    class EmailVerificationTokenRequest(BaseModel):
        token: str = Field(min_length=20, max_length=256)

    class AskRequest(BaseModel):
        question: str = Field(min_length=1, max_length=2000)
        chart: ChartRequest

    class LogPredictionRequest(BaseModel):
        category: str
        statement: str

    class OutcomeRequest(BaseModel):
        accurate: bool
        notes: str

    class SaveProfileRequest(BaseModel):
        label: str
        pii: BirthPII
        tradition: str = "vedic"

    class NearbyRequest(BaseModel):
        latitude: float
        longitude: float
        puja_id: str
        preferred_language: str | None = None
        delivery_mode: DeliveryMode = DeliveryMode.IN_PERSON

    class KYCReviewRequest(BaseModel):
        status: KYCStatus

    class AvailabilityRequest(BaseModel):
        available: bool

    class StatusUpdateRequest(BaseModel):
        status: BookingStatus

    class OTPVerifyRequest(BaseModel):
        otp_code: str

    @application.get("/", response_class=HTMLResponse)
    def serve_web_app() -> HTMLResponse:
        if not web_index.is_file():
            # Never report a healthy-looking placeholder page when the frontend
            # bundle is absent. This previously made a broken container appear
            # deployed even though customers could not use the application.
            raise HTTPException(
                status_code=503,
                detail="The AstroAI web application assets are missing from this deployment.",
            )
        return HTMLResponse(content=web_index.read_text(encoding="utf-8"))

    @application.get("/manifest.webmanifest")
    def serve_manifest() -> FileResponse:
        return FileResponse(web_root / "manifest.webmanifest", media_type="application/manifest+json")

    @application.get("/sw.js")
    def serve_service_worker() -> FileResponse:
        return FileResponse(
            web_root / "sw.js",
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    @application.get("/icon.svg")
    def serve_app_icon() -> FileResponse:
        return FileResponse(web_root / "icon.svg", media_type="image/svg+xml")

    @application.get("/healthz")
    def healthz() -> dict[str, str]:
        try:
            with db.connection() as conn:
                conn.execute("SELECT 1")
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Database readiness check failed") from exc
        required_assets = (
            web_index,
            web_root / "manifest.webmanifest",
            web_root / "sw.js",
            web_root / "icon.svg",
        )
        missing_assets = [asset.name for asset in required_assets if not asset.is_file()]
        if missing_assets:
            raise HTTPException(
                status_code=503,
                detail="Web application assets are missing: " + ", ".join(missing_assets),
            )
        return {"status": "ok", "version": "2.0.0"}

    @application.get("/v1/config/features")
    def list_features() -> dict[str, bool]:
        ai_provider_configured = bool(
            (os.environ.get("LLM_API_KEY") and os.environ.get("LLM_API_URL"))
            or (os.environ.get("FALLBACK_LLM_API_KEY") and os.environ.get("FALLBACK_LLM_API_URL"))
        )
        return {
            "marketplace_booking_enabled": marketplace_booking_enabled,
            "ai_provider_configured": ai_provider_configured,
        }

    @application.get("/v1/locations/search")
    def search_locations(request: Request, q: str = Query(min_length=2, max_length=100)) -> list[dict[str, str | float]]:
        """Search global settlements using OpenStreetMap-derived Photon data.

        Results are cached in-process to reduce upstream traffic. The public pilot
        must retain OpenStreetMap attribution and treat this free geocoder as a
        best-effort dependency, not an availability SLA.
        """
        nonlocal location_last_upstream_request
        query = " ".join(q.split())
        if len(query) < 2:
            return []
        client_ip = request_client_ip(request)
        consume_rate_limit(f"location:{client_ip}", 30, 60)
        cache_key = query.casefold()
        now = time.monotonic()
        with location_cache_lock:
            cached = location_cache.get(cache_key)
            if cached and now - cached[0] < 21600:
                return cached[1]
            if now - location_last_upstream_request < 1.0:
                raise HTTPException(status_code=429, detail="Please wait a moment before searching again.")
            location_last_upstream_request = now

        try:
            response = httpx.get(
                "https://photon.komoot.io/api/",
                params=[("q", query), ("limit", "8"), ("lang", "en"), ("layer", "city"), ("layer", "locality")],
                headers={"User-Agent": "AstroAI-Global/2.0 (global city search)"},
                timeout=6.0,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(
                status_code=503,
                detail="Global location search is temporarily unavailable. Please try again.",
            ) from exc

        results: list[dict[str, str | float]] = []
        for feature in payload.get("features", []):
            properties = feature.get("properties") or {}
            geometry = feature.get("geometry") or {}
            coordinates = geometry.get("coordinates") or []
            if len(coordinates) < 2:
                continue
            place_type = str(
                properties.get("type")
                or (properties.get("osm_value") if properties.get("osm_key") == "place" else "")
            ).casefold()
            if place_type not in {"city", "town", "village", "municipality", "locality", "hamlet"}:
                continue
            city_name = properties.get("city") or properties.get("name")
            country = properties.get("country")
            if not city_name or not country:
                continue
            try:
                longitude, latitude = float(coordinates[0]), float(coordinates[1])
                if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                    continue
                timezone_name = timezone_finder.timezone_at(lat=latitude, lng=longitude)
            except (TypeError, ValueError):
                continue
            if not timezone_name:
                continue
            state = properties.get("state")
            label_parts = [str(city_name)]
            if state and str(state).casefold() != str(city_name).casefold():
                label_parts.append(str(state))
            label_parts.append(str(country))
            results.append({
                "id": f"{latitude:.5f}:{longitude:.5f}",
                "label": ", ".join(label_parts),
                "city": str(city_name),
                "country": str(country),
                "country_code": str(properties.get("countrycode") or "").upper(),
                "latitude": latitude,
                "longitude": longitude,
                "timezone": timezone_name,
            })

        with location_cache_lock:
            if len(location_cache) >= 256:
                oldest_key = min(location_cache, key=lambda key: location_cache[key][0])
                location_cache.pop(oldest_key, None)
            location_cache[cache_key] = (now, results)
        return results

    @application.get("/v1/config/currencies")
    def list_currencies() -> dict[str, float]:
        try:
            return get_fx_rates()
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    # --- Auth Routes (Privilege-escalation hardened) ---
    @application.post("/v1/auth/register", response_model=AuthResponse)
    def register(req: RegisterRequest, request: Request) -> AuthResponse:
        try:
            consume_rate_limit(
                f"register-ip:{request_client_ip(request)}", auth_register_ip_limit, auth_register_ip_window
            )
            rate_key, window_start = consume_rate_limit(
                f"register:{req.email.strip().lower()}", auth_register_limit, auth_register_window
            )
            # Public registration always creates a seeker. Admin provisioning is an
            # out-of-band operational action and is never triggered by email matching.
            response = auth_service.register(req)
            clear_rate_limit(rate_key, window_start)
            smtp_host = os.environ.get("SMTP_HOST", "").strip()
            smtp_from = os.environ.get("SMTP_FROM", "").strip()
            public_url = os.environ.get("PUBLIC_APP_URL", "").rstrip("/")
            if smtp_host and smtp_from and public_url.startswith("https://"):
                verification_token = auth_service.create_email_verification(response.user.user_id)
                if verification_token:
                    try:
                        message = EmailMessage()
                        message["Subject"] = "Verify your AstroAI email"
                        message["From"] = smtp_from
                        message["To"] = response.user.email
                        message.set_content(
                            "Verify your email address using this link: "
                            + public_url + "/#verify_email_token=" + verification_token
                        )
                        smtp_port = int(os.environ.get("SMTP_PORT", "587"))
                        smtp_username = os.environ.get("SMTP_USERNAME")
                        smtp_password = os.environ.get("SMTP_PASSWORD", "")
                        if os.environ.get("SMTP_USE_SSL", "0") == "1":
                            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as server:
                                if smtp_username:
                                    server.login(smtp_username, smtp_password)
                                server.send_message(message)
                        else:
                            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                                server.starttls()
                                if smtp_username:
                                    server.login(smtp_username, smtp_password)
                                server.send_message(message)
                    except (OSError, smtplib.SMTPException, ValueError) as exc:
                        logging.getLogger("astroai.auth").error(
                            "email_verification_delivery_failed", extra={"exception_type": type(exc).__name__}
                        )
            return response
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @application.post("/v1/auth/login", response_model=AuthResponse)
    def login(req: LoginRequest, request: Request) -> AuthResponse:
        consume_rate_limit(
            f"login-ip:{request_client_ip(request)}", auth_login_ip_limit, auth_login_ip_window
        )
        rate_key, window_start = consume_rate_limit(
            f"login:{req.email.strip().lower()}", auth_login_limit, auth_login_window
        )
        try:
            response = auth_service.login(req)
            clear_rate_limit(rate_key, window_start)
            return response
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @application.post("/v1/auth/email-verification/complete")
    def complete_email_verification(req: EmailVerificationTokenRequest) -> dict[str, str]:
        if not auth_service.verify_email(req.token):
            raise HTTPException(status_code=400, detail="Email verification link is invalid or expired.")
        return {"status": "email_verified"}

    @application.post("/v1/auth/email-verification/request")
    def request_email_verification(request: Request, user: TokenUser = Depends(current_user)) -> dict[str, str]:
        consume_rate_limit(f"email-verification-ip:{request_client_ip(request)}", 5, 900)
        consume_rate_limit(f"email-verification-user:{user.user_id}", 3, 3600)
        public_url = os.environ.get("PUBLIC_APP_URL", "").rstrip("/")
        if not (os.environ.get("SMTP_HOST", "").strip() and os.environ.get("SMTP_FROM", "").strip() and public_url.startswith("https://")):
            return {"message": "Email verification delivery is not configured."}
        token = auth_service.create_email_verification(user.user_id)
        if token:
            try:
                message = EmailMessage()
                message["Subject"] = "Verify your AstroAI email"
                message["From"] = os.environ["SMTP_FROM"].strip()
                message["To"] = user.email
                message.set_content("Verify your email address using this link: " + public_url + "/#verify_email_token=" + token)
                smtp_host = os.environ["SMTP_HOST"].strip()
                smtp_port = int(os.environ.get("SMTP_PORT", "587"))
                smtp_username = os.environ.get("SMTP_USERNAME")
                smtp_password = os.environ.get("SMTP_PASSWORD", "")
                if os.environ.get("SMTP_USE_SSL", "0") == "1":
                    with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as server:
                        if smtp_username:
                            server.login(smtp_username, smtp_password)
                        server.send_message(message)
                else:
                    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                        server.starttls()
                        if smtp_username:
                            server.login(smtp_username, smtp_password)
                        server.send_message(message)
            except (OSError, smtplib.SMTPException, ValueError) as exc:
                logging.getLogger("astroai.auth").error(
                    "email_verification_delivery_failed", extra={"exception_type": type(exc).__name__}
                )
                raise HTTPException(status_code=503, detail="Email verification is temporarily unavailable.") from exc
        return {"message": "If your account needs verification, instructions will be sent."}

    @application.post("/v1/auth/password-reset/request")
    def request_password_reset(req: PasswordResetRequest, request: Request) -> dict[str, str]:
        consume_rate_limit(
            f"password-reset-ip:{request_client_ip(request)}", 5, 900
        )
        # The endpoint deliberately remains inert until an operator configures
        # a real SMTP delivery route. No reset token is returned by the API.
        smtp_host = os.environ.get("SMTP_HOST", "").strip()
        smtp_from = os.environ.get("SMTP_FROM", "").strip()
        if smtp_host and smtp_from:
            issued = auth_service.create_password_reset(req.email)
            if issued:
                token, recipient = issued
                message = EmailMessage()
                message["Subject"] = "Reset your AstroAI password"
                message["From"] = smtp_from
                message["To"] = recipient
                base_url = os.environ.get("PUBLIC_APP_URL", "").rstrip("/")
                if not base_url.startswith("https://"):
                    raise HTTPException(status_code=503, detail="Password recovery delivery is not configured.")
                message.set_content(
                    "A password reset was requested for your AstroAI account. "
                    "If you requested this, use the link below within 30 minutes. "
                    "If you did not request it, you can ignore this email.\n\n"
                    f"{base_url}/#reset_token={token}\n"
                )
                try:
                    port = int(os.environ.get("SMTP_PORT", "587"))
                    username = os.environ.get("SMTP_USERNAME")
                    password = os.environ.get("SMTP_PASSWORD")
                    if os.environ.get("SMTP_USE_SSL", "0") == "1":
                        with smtplib.SMTP_SSL(smtp_host, port, timeout=10) as server:
                            if username:
                                server.login(username, password or "")
                            server.send_message(message)
                    else:
                        with smtplib.SMTP(smtp_host, port, timeout=10) as server:
                            server.starttls()
                            if username:
                                server.login(username, password or "")
                            server.send_message(message)
                except (OSError, smtplib.SMTPException, ValueError) as exc:
                    logging.getLogger("astroai.auth").error(
                        "password_reset_delivery_failed", extra={"exception_type": type(exc).__name__}
                    )
                    raise HTTPException(status_code=503, detail="Password recovery is temporarily unavailable.") from exc
        return {"message": "If an account exists for that email, password reset instructions will be sent."}

    @application.post("/v1/auth/password-reset/complete")
    def complete_password_reset(req: PasswordResetCompleteRequest) -> dict[str, str]:
        if not auth_service.reset_password(req.token, req.new_password):
            raise HTTPException(status_code=400, detail="Password reset link is invalid or expired.")
        return {"status": "password_reset"}

    @application.post("/v1/auth/logout")
    def logout(user: TokenUser = Depends(current_user)) -> dict[str, str]:
        if user.session_id:
            auth_service.revoke_session(user.user_id, user.session_id)
        return {"status": "logged_out"}

    @application.post("/v1/auth/logout-all")
    def logout_all(user: TokenUser = Depends(current_user)) -> dict[str, str | int]:
        revoked = auth_service.revoke_all_sessions(user.user_id)
        return {"status": "all_sessions_revoked", "revoked_sessions": revoked}

    @application.get("/v1/auth/me", response_model=TokenUser)
    def me(user: TokenUser = Depends(current_user)) -> TokenUser:
        return user

    # --- Encrypted Birth Profiles (AES-256-GCM) ---
    @application.post("/v1/profiles")
    def save_birth_profile(
        req: SaveProfileRequest, user: TokenUser = Depends(current_user)
    ) -> dict[str, str]:
        pid = profile_service.save_profile(user.user_id, req.label, req.pii, req.tradition)
        return {"profile_id": pid}

    @application.get("/v1/profiles/{profile_id}", response_model=BirthPII)
    def get_birth_profile(
        profile_id: str, user: TokenUser = Depends(current_user)
    ) -> BirthPII:
        try:
            return profile_service.get_profile(user.user_id, profile_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- Astrology Chart (Vedic + Western, Timezone-Aware) & AI ---
    @application.post("/v1/charts/generate", response_model=AstrologyChart)
    def create_chart(req: ChartRequest, request: Request) -> AstrologyChart:
        client_ip = request_client_ip(request)
        consume_rate_limit(f"chart:{client_ip}", 30, 60)
        try:
            return generate_chart(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/v1/ai/ask", response_model=AIResponse)
    def ask_ai(req: AskRequest, request: Request, user: TokenUser = Depends(current_user)) -> AIResponse:
        # Apply both IP and account quotas before expensive chart computation or provider calls.
        consume_rate_limit(
            f"ai-ask-ip:{request_client_ip(request)}", ai_ask_ip_limit, ai_ask_ip_window
        )
        consume_ai_quota(user.user_id)
        try:
            chart = generate_chart(req.chart)
            return orchestrator.ask(req.question, chart.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/v1/synastry/analyze", response_model=SynastryResult)
    def analyze_synastry(req: SynastryRequest, request: Request) -> SynastryResult:
        enforce_public_compute_limit(request, "synastry")
        return compute_synastry(req)

    @application.get("/v1/calendar/muhurat.ics", response_class=PlainTextResponse)
    def export_muhurat_ics(
        title: str = Query(default="Auspicious Muhurat Window"),
        date: str = Query(min_length=8, max_length=8, pattern=r"^\d{8}$"),
        start: str = Query(min_length=4, max_length=4, pattern=r"^\d{4}$"),
        end: str = Query(min_length=4, max_length=4, pattern=r"^\d{4}$"),
        description: str = Query(default="Personalized AstroAI Muhurat reminder"),
    ) -> PlainTextResponse:
        ics = build_muhurat_ics(title, date, start, end, description)
        return PlainTextResponse(
            content=ics,
            media_type="text/calendar",
            headers={"Content-Disposition": 'attachment; filename="muhurat.ics"'},
        )

    # --- Habit & Remedy Tracker (21/40-day) ---
    @application.post("/v1/habits", response_model=HabitItem)
    def create_habit(
        req: CreateHabitRequest, user: TokenUser = Depends(current_user)
    ) -> HabitItem:
        return habit_service.create_habit(user.user_id, req)

    @application.get("/v1/habits", response_model=list[HabitItem])
    def list_habits(user: TokenUser = Depends(current_user)) -> list[HabitItem]:
        return habit_service.list_habits(user.user_id)

    @application.post("/v1/habits/{habit_id}/checkin", response_model=HabitItem)
    def checkin_habit(
        habit_id: str, user: TokenUser = Depends(current_user)
    ) -> HabitItem:
        try:
            return habit_service.checkin(habit_id, user.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- Prediction Accuracy Journal ---
    @application.post("/v1/journal/predictions", response_model=PredictionEntry)
    def log_prediction(
        req: LogPredictionRequest, user: TokenUser = Depends(current_user)
    ) -> PredictionEntry:
        return journal.log_prediction(user.user_id, req.category, req.statement)

    @application.post("/v1/journal/predictions/{prediction_id}/outcome", response_model=PredictionEntry)
    def record_outcome(
        prediction_id: str, req: OutcomeRequest, user: TokenUser = Depends(current_user)
    ) -> PredictionEntry:
        try:
            return journal.record_outcome(prediction_id, user.user_id, req.accurate, req.notes)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.get("/v1/journal/accuracy")
    def get_accuracy(user: TokenUser = Depends(current_user)) -> dict[str, float]:
        return {"accuracy_percent": journal.get_accuracy_rate(user.user_id)}

    # --- Global Puja Catalog & Guruji Onboarding / KYC / Dispatch ---
    @application.get("/v1/pujas/catalog", response_model=list[PujaPackage])
    def list_pujas(
        currency: str = Query(default="USD"),
        category: str | None = Query(default=None),
        delivery_mode: DeliveryMode | None = Query(default=None),
    ) -> list[PujaPackage]:
        try:
            return guruji_engine.list_catalog(currency, category, delivery_mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/v1/guruji/register", response_model=GurujiProfile)
    def register_guruji(
        req: GurujiRegisterRequest, user: TokenUser = Depends(current_user)
    ) -> GurujiProfile:
        try:
            return guruji_engine.register_guruji(user.user_id, req)
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @application.get("/v1/admin/gurujis", response_model=list[GurujiProfile])
    def admin_list_gurujis(
        kyc_status: KYCStatus | None = Query(default=None),
        _admin: TokenUser = Depends(require_current_role(UserRole.ADMIN)),
    ) -> list[GurujiProfile]:
        return guruji_engine.list_gurujis(kyc_status)

    @application.post("/v1/guruji/{guruji_id}/kyc", response_model=GurujiProfile)
    def review_guruji_kyc(
        guruji_id: str,
        req: KYCReviewRequest,
        admin: TokenUser = Depends(require_current_role(UserRole.ADMIN)),
    ) -> GurujiProfile:
        try:
            return guruji_engine.review_kyc(guruji_id, req.status, admin.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.post("/v1/guruji/availability", response_model=GurujiProfile)
    def toggle_availability(
        req: AvailabilityRequest, user: TokenUser = Depends(current_user)
    ) -> GurujiProfile:
        try:
            return guruji_engine.set_availability(user.user_id, req.available)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.post("/v1/guruji/nearby", response_model=list[NearbyGurujiResult])
    def find_nearby_gurujis(req: NearbyRequest, request: Request) -> list[NearbyGurujiResult]:
        enforce_public_compute_limit(request, "guruji-nearby")
        try:
            return guruji_engine.find_nearby(
                req.latitude, req.longitude, req.puja_id, req.preferred_language, req.delivery_mode
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.post("/v1/guruji/book", response_model=PujaBooking)
    def book_guruji(
        req: PujaBookingRequest, user: TokenUser = Depends(current_user)
    ) -> PujaBooking:
        if not marketplace_booking_enabled:
            raise HTTPException(
                status_code=503,
                detail="Puja booking is paused in the public beta until verified provider, scheduling, notification and payment operations are enabled.",
            )
        try:
            return guruji_engine.create_booking(user.user_id, req)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @application.post("/v1/guruji/bookings/{booking_id}/status", response_model=PujaBooking)
    def update_guruji_booking_status(
        booking_id: str, req: StatusUpdateRequest, user: TokenUser = Depends(current_user)
    ) -> PujaBooking:
        try:
            return guruji_engine.update_status(booking_id, req.status, user.user_id, user.role.value)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/v1/guruji/bookings/{booking_id}/verify-otp", response_model=PujaBooking)
    def verify_guruji_otp(
        booking_id: str, req: OTPVerifyRequest, user: TokenUser = Depends(current_user)
    ) -> PujaBooking:
        try:
            consume_rate_limit(f"otp:{user.user_id}:{booking_id}", otp_verify_limit, otp_verify_window)
            return guruji_engine.verify_otp_and_start(booking_id, req.otp_code, user.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    # --- Global Multi-Currency Payments (Stripe + Razorpay) ---
    @application.post("/v1/payments/create-order", response_model=PaymentOrderResponse)
    def create_payment_order(
        req: CreateOrderRequest, user: TokenUser = Depends(current_user)
    ) -> PaymentOrderResponse:
        try:
            return payment_gateway.create_order(req.booking_id, user.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @application.post("/v1/payments/verify")
    def verify_payment(
        req: VerifyPaymentRequest, user: TokenUser = Depends(current_user)
    ) -> dict[str, str]:
        try:
            return payment_gateway.verify_payment(req, user.user_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @application.get("/v1/payments/status/{booking_id}")
    def get_payment_status(
        booking_id: str, user: TokenUser = Depends(current_user)
    ) -> dict[str, str]:
        try:
            return payment_gateway.get_payment_status(booking_id, user.user_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @application.post("/v1/payments/webhook/{provider}")
    async def payment_webhook(
        provider: PaymentProvider,
        request: Request,
        razorpay_signature: str = Header(default="", alias="X-Razorpay-Signature"),
        stripe_signature: str = Header(default="", alias="Stripe-Signature"),
        razorpay_event_id: str = Header(default="", alias="X-Razorpay-Event-Id"),
    ) -> dict[str, str]:
        max_body_bytes = 1_048_576
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > max_body_bytes:
                    raise HTTPException(status_code=413, detail="Webhook payload is too large")
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid Content-Length")
        body_chunks: list[bytes] = []
        received_bytes = 0
        async for chunk in request.stream():
            received_bytes += len(chunk)
            if received_bytes > max_body_bytes:
                raise HTTPException(status_code=413, detail="Webhook payload is too large")
            body_chunks.append(chunk)
        raw_body = b"".join(body_chunks)
        signature = razorpay_signature if provider == PaymentProvider.RAZORPAY else stripe_signature
        try:
            return payment_gateway.process_webhook(
                provider, raw_body, signature, razorpay_event_id or None
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- GDPR / DPDP Privacy Compliance ---
    @application.get("/v1/privacy/export")
    def export_data(user: TokenUser = Depends(current_user)) -> dict:
        return privacy_service.export_user_data(user.user_id)

    @application.delete("/v1/privacy/account")
    def delete_account(
        req: AccountDeletionRequest, user: TokenUser = Depends(current_user)
    ) -> dict[str, str]:
        if not auth_service.verify_user_password(user.user_id, req.current_password):
            raise HTTPException(status_code=403, detail="Password verification failed")
        privacy_service.delete_user_account(user.user_id)
        return {"status": "deleted"}

    # --- Novel / Patent-Candidate Engines ---
    @application.post("/v1/novel/cross-tradition-consensus", response_model=ConsensusVectorResponse)
    def cross_tradition_consensus(req: ChartRequest, request: Request) -> ConsensusVectorResponse:
        client_ip = request_client_ip(request)
        consume_rate_limit(f"consensus:{client_ip}", 30, 60)
        try:
            return compute_cross_tradition_consensus(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/v1/novel/bayesian-calibration", response_model=CalibrationResponse)
    def bayesian_calibration(req: CalibrationRequest, request: Request) -> CalibrationResponse:
        enforce_public_compute_limit(request, "bayesian-calibration")
        try:
            return compute_bayesian_calibration(req)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/v1/novel/proof-of-ritual", response_model=ProofOfRitualCertificate)
    def proof_of_ritual(
        req: ProofOfRitualRequest, _user: TokenUser = Depends(current_user)
    ) -> ProofOfRitualCertificate:
        raise HTTPException(
            status_code=501,
            detail="Ritual verification is not available: media provenance, consent and trusted digital signing are not implemented.",
        )

    @application.post("/v1/ai/decision-windows", response_model=DecisionWindowResponse)
    def decision_windows(req: DecisionWindowRequest) -> DecisionWindowResponse:
        raise HTTPException(
            status_code=501,
            detail="Personalized Muhurat ranking is disabled until astronomical transit and location-specific Panchang validation is complete.",
        )

    @application.post("/v1/ai/rectify-birth-time", response_model=BirthTimeRectificationResponse)
    def btr_rectify(req: BirthTimeRectificationRequest) -> BirthTimeRectificationResponse:
        raise HTTPException(
            status_code=501,
            detail="Birth-time rectification is disabled until the milestone-scoring method is independently validated.",
        )

    configure_tracing(application)
    return application


app = create_app()
