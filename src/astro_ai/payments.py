import hashlib
import hmac
import json
import os
import time
import threading
from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4

import httpx
from pydantic import BaseModel

from astro_ai.db import Database


class PaymentProvider(str, Enum):
    STRIPE = "stripe"
    RAZORPAY = "razorpay"


# Rates are refreshed from the free Frankfurter reference-rate API. Never
# silently price a transaction using a baked-in or indefinitely stale rate.
FX_RATES_FROM_USD: dict[str, float] = {"USD": 1.0}
_FX_RATES_UPDATED_AT = 0.0
_FX_RATES_LOCK = threading.Lock()
_PAYMENT_SUPPORTED_CURRENCIES = {"USD", "INR", "GBP", "EUR", "CAD", "AUD", "SGD"}


def get_fx_rates() -> dict[str, float]:
    global _FX_RATES_UPDATED_AT
    now = time.monotonic()
    with _FX_RATES_LOCK:
        if now - _FX_RATES_UPDATED_AT < 3600 and len(FX_RATES_FROM_USD) > 1:
            return dict(FX_RATES_FROM_USD)
        try:
            response = httpx.get(
                "https://api.frankfurter.dev/v1/latest",
                params={"base": "USD"},
                headers={"User-Agent": "AstroAI-Global/2.0 (currency reference rates)"},
                timeout=5.0,
            )
            response.raise_for_status()
            payload = response.json()
            source_rates = payload.get("rates") or {}
            refreshed = {"USD": 1.0}
            for currency, value in source_rates.items():
                if (
                    isinstance(currency, str)
                    and len(currency) == 3
                    and currency.isalpha()
                    and isinstance(value, (int, float))
                    and value > 0
                ):
                    refreshed[currency.upper()] = float(value)
            if len(refreshed) < 2:
                raise ValueError("FX provider returned no supported reference rates.")
            FX_RATES_FROM_USD.clear()
            FX_RATES_FROM_USD.update(refreshed)
            _FX_RATES_UPDATED_AT = now
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            if len(FX_RATES_FROM_USD) > 1 and now - _FX_RATES_UPDATED_AT < 259200:
                return dict(FX_RATES_FROM_USD)
            # USD is the base currency and needs no external conversion rate.
            return {"USD": 1.0}
        return dict(FX_RATES_FROM_USD)

CURRENCY_SYMBOLS: dict[str, str] = {
    "USD": "$",
    "INR": "₹",
    "GBP": "£",
    "EUR": "€",
    "CAD": "C$",
    "AUD": "A$",
    "SGD": "S$",
    "AED": "AED ",
}


def select_provider(currency: str) -> PaymentProvider:
    cur = currency.upper()
    rates = get_fx_rates()
    if cur not in _PAYMENT_SUPPORTED_CURRENCIES or cur not in rates:
        raise ValueError(f"Payments are not enabled for currency: {cur}")
    return PaymentProvider.RAZORPAY if cur == "INR" else PaymentProvider.STRIPE


def convert_usd_to_minor(amount_usd: float, currency: str) -> int:
    cur = currency.upper()
    rates = get_fx_rates()
    if cur not in rates:
        raise ValueError(f"Unsupported currency: {cur}")
    converted = amount_usd * rates[cur]
    return int(round(converted * 100))


class CreateOrderRequest(BaseModel):
    booking_id: str


class PaymentOrderResponse(BaseModel):
    provider: PaymentProvider
    order_id: str
    booking_id: str
    amount_minor: int
    currency: str
    public_key: str
    mode: str
    client_secret: str | None = None


class VerifyPaymentRequest(BaseModel):
    booking_id: str
    provider_order_id: str
    provider_payment_id: str
    signature: str


class PaymentGateway:
    """Global multi-currency payment router: Razorpay (INR) + Stripe for the explicitly supported currencies."""

    def __init__(
        self,
        db: Database,
        razorpay_key_id: str | None = None,
        razorpay_key_secret: str | None = None,
        razorpay_webhook_secret: str | None = None,
        stripe_publishable_key: str | None = None,
        stripe_secret_key: str | None = None,
        stripe_webhook_secret: str | None = None,
    ) -> None:
        self._db = db
        production = os.environ.get("ENV", "development").lower() == "production"
        required = {
            "RAZORPAY_KEY_ID": razorpay_key_id or os.environ.get("RAZORPAY_KEY_ID"),
            "RAZORPAY_KEY_SECRET": razorpay_key_secret or os.environ.get("RAZORPAY_KEY_SECRET"),
            "RAZORPAY_WEBHOOK_SECRET": razorpay_webhook_secret or os.environ.get("RAZORPAY_WEBHOOK_SECRET"),
            "STRIPE_PUBLISHABLE_KEY": stripe_publishable_key or os.environ.get("STRIPE_PUBLISHABLE_KEY"),
            "STRIPE_SECRET_KEY": stripe_secret_key or os.environ.get("STRIPE_SECRET_KEY"),
            "STRIPE_WEBHOOK_SECRET": stripe_webhook_secret or os.environ.get("STRIPE_WEBHOOK_SECRET"),
        }
        razorpay_live = os.environ.get("RAZORPAY_LIVE_API", "0") == "1"
        stripe_live = os.environ.get("STRIPE_LIVE_API", "0") == "1"

        # Payment credentials are required only when that provider's live
        # integration is explicitly enabled. A public beta can run with
        # payments disabled and must never need fabricated provider secrets.
        missing = []
        if production and razorpay_live:
            missing.extend(
                name for name in (
                    "RAZORPAY_KEY_ID",
                    "RAZORPAY_KEY_SECRET",
                    "RAZORPAY_WEBHOOK_SECRET",
                ) if not required[name]
            )
        if production and stripe_live:
            missing.extend(
                name for name in (
                    "STRIPE_PUBLISHABLE_KEY",
                    "STRIPE_SECRET_KEY",
                    "STRIPE_WEBHOOK_SECRET",
                ) if not required[name]
            )
        if missing:
            raise RuntimeError("Missing enabled payment provider secrets: " + ", ".join(missing))

        test_defaults = not production
        self.razorpay_key_id = required["RAZORPAY_KEY_ID"] or ("rzp_test_placeholder" if test_defaults else "")
        self.razorpay_key_secret = required["RAZORPAY_KEY_SECRET"] or ("test-only-not-a-live-secret" if test_defaults else "")
        self.razorpay_webhook_secret = required["RAZORPAY_WEBHOOK_SECRET"] or ("test-only-webhook-secret" if test_defaults else "")
        self.stripe_publishable_key = required["STRIPE_PUBLISHABLE_KEY"] or ("pk_test_placeholder" if test_defaults else "")
        self.stripe_secret_key = required["STRIPE_SECRET_KEY"] or ("test-only-not-a-live-secret" if test_defaults else "")
        self.stripe_webhook_secret = required["STRIPE_WEBHOOK_SECRET"] or ("test-only-webhook-secret" if test_defaults else "")

    def create_order(self, booking_id: str, user_id: str) -> PaymentOrderResponse:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT booking_id, user_id, currency, total_amount_minor, payment_provider FROM bookings WHERE booking_id = ?",
                (booking_id,),
            ).fetchone()
            if not row:
                raise KeyError(f"Booking {booking_id} not found")
            if row["user_id"] != user_id:
                raise PermissionError("Cannot create payment order for another user's booking")

            currency = row["currency"]
            amount_minor = int(row["total_amount_minor"])
            provider = PaymentProvider(row["payment_provider"])
            client_secret = None

            if provider == PaymentProvider.RAZORPAY:
                if os.environ.get("ENV", "development").lower() == "production" and os.environ.get("RAZORPAY_LIVE_API") != "1":
                    raise RuntimeError("Razorpay live order creation is not enabled; refusing to create a test order in production.")
                if os.environ.get("RAZORPAY_LIVE_API") == "1":
                    resp = httpx.post(
                        "https://api.razorpay.com/v1/orders",
                        auth=(self.razorpay_key_id, self.razorpay_key_secret),
                        json={"amount": amount_minor, "currency": "INR", "receipt": booking_id, "notes": {"booking_id": booking_id}},
                        timeout=10.0,
                    )
                    resp.raise_for_status()
                    order_id = resp.json()["id"]
                    mode = "live"
                else:
                    order_id = f"order_{uuid4().hex[:14]}"
                    mode = "test"
                public_key = self.razorpay_key_id
            else:
                if os.environ.get("ENV", "development").lower() == "production" and os.environ.get("STRIPE_LIVE_API") != "1":
                    raise RuntimeError("Stripe live order creation is not enabled; refusing to create a test order in production.")
                if os.environ.get("STRIPE_LIVE_API") == "1":
                    resp = httpx.post(
                        "https://api.stripe.com/v1/payment_intents",
                        auth=(self.stripe_secret_key, ""),
                        data={
                            "amount": str(amount_minor),
                            "currency": currency.lower(),
                            "metadata[booking_id]": booking_id,
                        },
                        timeout=10.0,
                    )
                    resp.raise_for_status()
                    order_id = resp.json()["id"]
                    client_secret = resp.json().get("client_secret")
                    if not client_secret:
                        raise RuntimeError("Stripe did not return a PaymentIntent client secret.")
                    mode = "live"
                else:
                    order_id = f"pi_{uuid4().hex[:14]}"
                    mode = "test"
                public_key = self.stripe_publishable_key

            conn.execute(
                "UPDATE bookings SET provider_order_id = ? WHERE booking_id = ?",
                (order_id, booking_id),
            )

        return PaymentOrderResponse(
            provider=provider,
            order_id=order_id,
            booking_id=booking_id,
            amount_minor=amount_minor,
            currency=currency,
            public_key=public_key,
            mode=mode,
            client_secret=client_secret,
        )

    def sign_payment(self, provider: PaymentProvider, order_id: str, payment_id: str) -> str:
        secret = self.razorpay_key_secret if provider == PaymentProvider.RAZORPAY else self.stripe_secret_key
        msg = f"{order_id}|{payment_id}".encode("utf-8")
        return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def verify_payment(self, req: VerifyPaymentRequest, user_id: str) -> dict[str, str]:
        if os.environ.get("ENV", "development").lower() == "production":
            raise RuntimeError(
                "Direct payment confirmation is disabled in production until provider-specific webhook reconciliation is enabled."
            )
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT booking_id, user_id, payment_provider, provider_order_id FROM bookings WHERE booking_id = ? AND provider_order_id = ?",
                (req.booking_id, req.provider_order_id),
            ).fetchone()
            if not row:
                raise KeyError("Booking or matching payment order not found.")
            if row["user_id"] != user_id:
                raise PermissionError("Cannot verify payment for another user's booking.")
            provider = PaymentProvider(row["payment_provider"])
            expected = self.sign_payment(provider, req.provider_order_id, req.provider_payment_id)
            if not hmac.compare_digest(expected, req.signature):
                raise ValueError(f"Invalid {provider.value} payment signature.")
            conn.execute(
                "UPDATE bookings SET payment_status = 'PAID', provider_payment_id = ? WHERE booking_id = ?",
                (req.provider_payment_id, req.booking_id),
            )
        return {
            "status": "PAID",
            "provider": provider.value,
            "booking_id": req.booking_id,
            "payment_id": req.provider_payment_id,
        }

    def verify_webhook(self, provider: PaymentProvider, raw_body: bytes, signature: str) -> bool:
        # Reject webhook traffic for providers that are disabled in production.
        # This prevents an empty/unconfigured secret from becoming a valid HMAC key.
        if os.environ.get("ENV", "development").lower() == "production":
            enabled_flag = "RAZORPAY_LIVE_API" if provider == PaymentProvider.RAZORPAY else "STRIPE_LIVE_API"
            if os.environ.get(enabled_flag, "0") != "1":
                return False

        if provider == PaymentProvider.RAZORPAY:
            expected = hmac.new(
                self.razorpay_webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
            ).hexdigest()
            return hmac.compare_digest(expected, signature.strip())

        # Stripe-Signature format: t=<unix timestamp>,v1=<hex HMAC>.
        values: dict[str, list[str]] = {}
        for part in signature.split(","):
            key, separator, value = part.strip().partition("=")
            if separator:
                values.setdefault(key, []).append(value)
        timestamps = values.get("t", [])
        signatures = values.get("v1", [])
        if not timestamps or not signatures:
            return False
        try:
            timestamp = int(timestamps[0])
        except ValueError:
            return False
        if abs(int(time.time()) - timestamp) > 300:
            return False
        signed_payload = str(timestamp).encode("ascii") + b"." + raw_body
        expected = hmac.new(
            self.stripe_webhook_secret.encode("utf-8"), signed_payload, hashlib.sha256
        ).hexdigest()
        return any(hmac.compare_digest(expected, candidate) for candidate in signatures)

    def process_webhook(
        self,
        provider: PaymentProvider,
        raw_body: bytes,
        signature: str,
        provider_event_id: str | None = None,
    ) -> dict[str, str]:
        if not self.verify_webhook(provider, raw_body, signature):
            raise ValueError("Invalid payment webhook signature.")
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid payment webhook payload.") from exc

        if provider == PaymentProvider.STRIPE:
            event_id = str(payload.get("id") or provider_event_id or "")
            event_type = str(payload.get("type") or "")
            payment = (payload.get("data") or {}).get("object") or {}
            order_id = payment.get("id")
            payment_id = payment.get("id")
            booking_id = (payment.get("metadata") or {}).get("booking_id")
            amount_minor = payment.get("amount_received") or payment.get("amount")
            currency = str(payment.get("currency") or "").upper()
            success_event = "payment_intent.succeeded"
            failure_event = "payment_intent.payment_failed"
        else:
            event_id = str(provider_event_id or hashlib.sha256(raw_body).hexdigest())
            event_type = str(payload.get("event") or "")
            payment = (((payload.get("payload") or {}).get("payment") or {}).get("entity") or {})
            order_id = payment.get("order_id")
            payment_id = payment.get("id")
            booking_id = (payment.get("notes") or {}).get("booking_id")
            amount_minor = payment.get("amount")
            currency = str(payment.get("currency") or "").upper()
            success_event = "payment.captured"
            failure_event = "payment.failed"

        if not event_id or not event_type:
            raise ValueError("Webhook event ID and type are required.")

        now = datetime.now(timezone.utc).isoformat()
        payload_hash = hashlib.sha256(raw_body).hexdigest()
        with self._db.connection() as conn:
            duplicate = conn.execute(
                "SELECT event_pk FROM payment_events WHERE provider = ? AND provider_event_id = ?",
                (provider.value, event_id),
            ).fetchone()
            if duplicate:
                return {"status": "duplicate", "provider": provider.value, "event_id": event_id}

            if event_type not in {success_event, failure_event}:
                inserted = conn.execute(
                    """INSERT OR IGNORE INTO payment_events
                       (event_pk, provider, provider_event_id, event_type, booking_id, received_at, payload_sha256)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (str(uuid4()), provider.value, event_id, event_type, booking_id, now, payload_hash),
                )
                if inserted.rowcount == 0:
                    return {"status": "duplicate", "provider": provider.value, "event_id": event_id}
                return {"status": "ignored", "provider": provider.value, "event_id": event_id}

            if not order_id or not payment_id or amount_minor is None or not currency:
                raise ValueError("Payment webhook is missing required payment fields.")

            row = conn.execute(
                """SELECT booking_id, payment_status, provider_payment_id, total_amount_minor, currency
                   FROM bookings WHERE provider_order_id = ? AND payment_provider = ?""",
                (order_id, provider.value),
            ).fetchone()
            if not row:
                raise KeyError("No booking matches the provider payment order.")
            if booking_id and booking_id != row["booking_id"]:
                raise ValueError("Webhook booking reference does not match the stored order.")
            if int(amount_minor) != int(row["total_amount_minor"]) or currency != row["currency"]:
                raise ValueError("Webhook amount or currency does not match the booking.")

            inserted = conn.execute(
                """INSERT OR IGNORE INTO payment_events
                   (event_pk, provider, provider_event_id, event_type, booking_id, received_at, payload_sha256)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (str(uuid4()), provider.value, event_id, event_type, row["booking_id"], now, payload_hash),
            )
            if inserted.rowcount == 0:
                return {"status": "duplicate", "provider": provider.value, "event_id": event_id}

            if event_type == success_event:
                if row["payment_status"] == "PAID" and row["provider_payment_id"] != payment_id:
                    raise ValueError("A different payment is already recorded for this booking.")
                conn.execute(
                    """UPDATE bookings SET payment_status = 'PAID', provider_payment_id = ?
                       WHERE booking_id = ? AND payment_status != 'PAID'""",
                    (payment_id, row["booking_id"]),
                )
                status = "paid"
            else:
                if row["payment_status"] != "PAID":
                    conn.execute(
                        "UPDATE bookings SET payment_status = 'FAILED' WHERE booking_id = ?",
                        (row["booking_id"],),
                    )
                status = "failed" if row["payment_status"] != "PAID" else "already_paid"

        return {
            "status": status,
            "provider": provider.value,
            "booking_id": row["booking_id"],
            "event_id": event_id,
        }


    def get_payment_status(self, booking_id: str, user_id: str) -> dict[str, str]:
        with self._db.connection() as conn:
            row = conn.execute(
                "SELECT booking_id, user_id, payment_status FROM bookings WHERE booking_id = ?",
                (booking_id,),
            ).fetchone()
        if not row:
            raise KeyError("Booking not found.")
        if row["user_id"] != user_id:
            raise PermissionError("Cannot view payment status for another user's booking.")
        return {"booking_id": booking_id, "payment_status": row["payment_status"]}
