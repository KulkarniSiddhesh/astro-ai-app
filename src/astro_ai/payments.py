import hashlib
import hmac
import os
from enum import Enum
from uuid import uuid4

import httpx
from pydantic import BaseModel

from astro_ai.db import Database


class PaymentProvider(str, Enum):
    STRIPE = "stripe"
    RAZORPAY = "razorpay"


# Baseline FX rates relative to 1 USD (override via live FX feed in production)
FX_RATES_FROM_USD: dict[str, float] = {
    "USD": 1.0,
    "INR": 84.0,
    "GBP": 0.79,
    "EUR": 0.92,
    "CAD": 1.38,
    "AUD": 1.52,
    "SGD": 1.34,
    "AED": 3.67,
}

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
    if cur not in FX_RATES_FROM_USD:
        raise ValueError(f"Unsupported currency: {cur}")
    return PaymentProvider.RAZORPAY if cur == "INR" else PaymentProvider.STRIPE


def convert_usd_to_minor(amount_usd: float, currency: str) -> int:
    cur = currency.upper()
    if cur not in FX_RATES_FROM_USD:
        raise ValueError(f"Unsupported currency: {cur}")
    converted = amount_usd * FX_RATES_FROM_USD[cur]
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


class VerifyPaymentRequest(BaseModel):
    booking_id: str
    provider_order_id: str
    provider_payment_id: str
    signature: str


class PaymentGateway:
    """Global multi-currency payment router: Razorpay (INR) + Stripe (USD/GBP/EUR/CAD/AUD/SGD/AED)."""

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
        if production:
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise RuntimeError("Missing production payment secrets: " + ", ".join(missing))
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

            if provider == PaymentProvider.RAZORPAY:
                if os.environ.get("ENV", "development").lower() == "production" and os.environ.get("RAZORPAY_LIVE_API") != "1":
                    raise RuntimeError("Razorpay live order creation is not enabled; refusing to create a test order in production.")
                if os.environ.get("RAZORPAY_LIVE_API") == "1":
                    resp = httpx.post(
                        "https://api.razorpay.com/v1/orders",
                        auth=(self.razorpay_key_id, self.razorpay_key_secret),
                        json={"amount": amount_minor, "currency": "INR", "receipt": booking_id},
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
        secret = self.razorpay_webhook_secret if provider == PaymentProvider.RAZORPAY else self.stripe_webhook_secret
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)
