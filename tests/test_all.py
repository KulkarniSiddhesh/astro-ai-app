import os
import tempfile
import unittest
import hashlib
import hmac
import json
import time
from fastapi.testclient import TestClient
from unittest.mock import patch

from astro_ai.security import BirthPII, PIIVault, sanitize_for_llm, sanitize_user_question
from astro_ai.ephemeris import ChartRequest, ChartTradition, generate_chart
from astro_ai.ai_orchestrator import GroundedAIOrchestrator
from astro_ai.auth import AuthService, UserRole
from astro_ai.db import Database
from astro_ai.payments import PaymentGateway, PaymentProvider, select_provider
from astro_ai.services import compute_synastry, SynastryRequest, build_muhurat_ics
from astro_ai.api import create_app


class TestSecurityAndEphemeris(unittest.TestCase):
    def test_pii_vault_roundtrip_and_sanitize(self) -> None:
        vault = PIIVault()
        pii = BirthPII(
            full_name="Jordan Lee",
            birth_date="1994-06-15",
            birth_time="09:15",
            birth_place="New York, USA",
            timezone="America/New_York",
            latitude=40.7128,
            longitude=-74.0060,
        )
        tok = vault.encrypt_pii(pii, "u-nyc")
        self.assertEqual(vault.decrypt_pii(tok, "u-nyc"), pii)
        with self.assertRaises(ValueError):
            PIIVault(master_key=b"short")
        # Ciphertext is bound to the owning account and authenticated against tampering.
        with self.assertRaises(Exception):
            vault.decrypt_pii(tok, "different-user")
        tampered = ("A" if tok[0] != "A" else "B") + tok[1:]
        with self.assertRaises(Exception):
            vault.decrypt_pii(tampered, "u-nyc")
        # Production key configuration must reject malformed base64, not silently decode it.
        with patch.dict(os.environ, {"PII_MASTER_KEY_B64": "not-valid-base64!!!"}, clear=True):
            with self.assertRaises(ValueError):
                PIIVault()
        self.assertEqual(
            sanitize_for_llm({"full_name": "Jordan", "latitude": 40.7, "lagna_sign": "Cancer"}),
            {"lagna_sign": "Cancer"},
        )

    def test_timezone_aware_vedic_and_western_charts(self) -> None:
        vedic = generate_chart(
            ChartRequest(
                birth_date="1994-06-15",
                birth_time="09:15",
                latitude=40.7128,
                longitude=-74.0060,
                timezone="America/New_York",
                tradition=ChartTradition.VEDIC,
            )
        )
        western = generate_chart(
            ChartRequest(
                birth_date="1994-06-15",
                birth_time="09:15",
                latitude=51.5074,
                longitude=-0.1278,
                timezone="Europe/London",
                tradition=ChartTradition.WESTERN,
            )
        )
        self.assertIn("Lahiri", vedic.ayanamsha)
        self.assertIn("XALEN Ephemeris", vedic.calculation_engine)
        self.assertTrue(vedic.birth_mahadasha_lord)
        self.assertTrue(vedic.active_mahadasha)
        self.assertEqual(western.ayanamsha, "Tropical (0.0°)")
        self.assertEqual(len(vedic.planets), 9)
        self.assertEqual(len(western.houses), 12)
        self.assertEqual(vedic.house_system, "Whole Sign")
        self.assertEqual(western.house_system, "Placidus")
        self.assertIn("XALEN", vedic.calculation_disclaimer)
        self.assertIn("calculated_at", vedic.daily_panchang)
        with self.assertRaises(ValueError):
            generate_chart(
                ChartRequest(birth_date="1994-06-15", birth_time="09:15", latitude=0, longitude=0, timezone="Invalid/Zone")
            )

    def test_synastry_ics_and_ai_circuit_breaker(self) -> None:
        c1 = generate_chart(ChartRequest(birth_date="1994-06-15", birth_time="09:15", latitude=40.7, longitude=-74.0, timezone="America/New_York"))
        c2 = generate_chart(ChartRequest(birth_date="1992-03-10", birth_time="14:00", latitude=51.5, longitude=-0.1, timezone="Europe/London"))
        syn = compute_synastry(SynastryRequest(relationship_type="cofounder", person_a=c1, person_b=c2))
        self.assertTrue(0 <= syn.compatibility_score <= 98)
        ics = build_muhurat_ics("Abhijit", "20261224", "0630", "0715", "Global test")
        self.assertIn("BEGIN:VCALENDAR", ics)

        def fail(_q: str, _c: dict) -> str:
            raise RuntimeError("down")

        ctx = {"tradition": "western", "lagna_sign": "Leo", "sun_sign": "Gemini", "moon_sign": "Virgo", "active_mahadasha": "Jupiter"}
        self.assertEqual(GroundedAIOrchestrator(lambda q, c: "ok", fail).ask("q", ctx).provider, "primary-llm")
        self.assertEqual(GroundedAIOrchestrator(fail, lambda q, c: "ok").ask("q", ctx).provider, "fallback-llm")
        self.assertEqual(GroundedAIOrchestrator(fail, fail).ask("q", ctx).provider, "deterministic-safe-fallback")


class TestGlobalPlatformEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.fx_patcher = patch("astro_ai.payments.get_fx_rates", return_value={
            "USD": 1.0, "INR": 83.0, "GBP": 0.78, "EUR": 0.91,
            "CAD": 1.36, "AUD": 1.50, "SGD": 1.33
        })
        self.fx_patcher.start()
        self.app = create_app(db_path=self._tmp.name)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.fx_patcher.stop()
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def test_global_catalog_multi_currency_payments_security_and_services(self) -> None:
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/healthz").json()["version"], "2.0.0")
        self.assertEqual(select_provider("INR"), PaymentProvider.RAZORPAY)
        self.assertEqual(select_provider("USD"), PaymentProvider.STRIPE)

        # Global catalog has 18 ceremonies
        cat_usd = self.client.get("/v1/pujas/catalog?currency=USD").json()
        cat_gbp = self.client.get("/v1/pujas/catalog?currency=GBP&delivery_mode=TEMPLE_SANKALP").json()
        self.assertEqual(len(cat_usd), 18)
        self.assertGreaterEqual(len(cat_gbp), 5)

        # Privilege escalation blocked: attempting to pass role="admin" still yields 'seeker'
        seeker_res = self.client.post(
            "/v1/auth/register",
            json={
                "email": "global@example.com",
                "full_name": "Alex Rivera",
                "password": "Password123!",
                "role": "admin",
                "preferred_currency": "USD",
                "preferred_timezone": "America/New_York",
            },
        )
        self.assertEqual(seeker_res.status_code, 200)
        self.assertEqual(seeker_res.json()["user"]["role"], "seeker")
        seeker_hdr = {"Authorization": f"Bearer {seeker_res.json()['access_token']}"}

        # Server-side admin promotion (never via public register API)
        admin_reg = self.client.post(
            "/v1/auth/register",
            json={"email": "ops@astroai.global", "full_name": "Ops Admin", "password": "Password123!", "preferred_timezone": "Asia/Kolkata"},
        )
        AuthService(Database(self._tmp.name)).promote_to_admin("ops@astroai.global")
        admin_login = self.client.post(
            "/v1/auth/login", json={"email": "ops@astroai.global", "password": "Password123!"}
        ).json()
        admin_hdr = {"Authorization": f"Bearer {admin_login['access_token']}"}

        # Global Guruji onboarding (London) + Admin KYC verification
        g_user = self.client.post(
            "/v1/auth/register",
            json={"email": "priest.uk@astroai.global", "full_name": "Pandit Sharma", "password": "Password123!", "preferred_timezone": "Europe/London"},
        ).json()
        g_hdr = {"Authorization": f"Bearer {g_user['access_token']}"}
        guru = self.client.post(
            "/v1/guruji/register",
            headers=g_hdr,
            json={
                "name": "Pandit Rajesh Sharma",
                "phone": "+447700900123",
                "country": "United Kingdom",
                "city": "London",
                "timezone": "Europe/London",
                "languages": ["English", "Hindi", "Sanskrit"],
                "specialties": ["satyanarayan", "griha_pravesh", "rudrabhishek"],
                "offers_video_epuja": True,
                "vedic_cert_id": "UK-VEDA-2026-88",
                "latitude": 51.5074,
                "longitude": -0.1278,
            },
        ).json()
        self.assertEqual(
            self.client.post(f"/v1/guruji/{guru['guruji_id']}/kyc", headers=seeker_hdr, json={"status": "VERIFIED"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/v1/guruji/{guru['guruji_id']}/kyc", headers=admin_hdr, json={"status": "VERIFIED"}).status_code,
            200,
        )
        self.assertEqual(len(self.client.get("/v1/admin/gurujis", headers=admin_hdr).json()), 1)

        # Book Live Video E-Puja in USD -> routes to Stripe
        usd_booking = self.client.post(
            "/v1/guruji/book",
            headers=seeker_hdr,
            json={
                "puja_id": "satyanarayan",
                "delivery_mode": "LIVE_VIDEO_EPUJA",
                "currency": "USD",
                "address": "Online (New York)",
            },
        ).json()
        self.assertEqual(usd_booking["payment_provider"], "stripe")
        self.assertIsNone(usd_booking["meeting_url"])
        self.assertRegex(usd_booking["customer_otp"], r"^\d{6}$")
        otp_path = f"/v1/guruji/bookings/{usd_booking['booking_id']}/verify-otp"
        db = Database(self._tmp.name)
        with db.connection() as conn:
            stored_otp = conn.execute(
                "SELECT otp_code, otp_hash, otp_expires_at FROM bookings WHERE booking_id = ?",
                (usd_booking["booking_id"],),
            ).fetchone()
            self.assertEqual(stored_otp["otp_code"], "")
            self.assertTrue(stored_otp["otp_hash"])
            self.assertTrue(stored_otp["otp_expires_at"])
        self.assertEqual(
            self.client.post(otp_path, headers=g_hdr, json={"otp_code": usd_booking["customer_otp"]}).status_code,
            400,
            "Unpaid bookings must not pass arrival verification",
        )
        stripe_order = self.client.post(
            "/v1/payments/create-order", headers=seeker_hdr, json={"booking_id": usd_booking["booking_id"]}
        ).json()
        self.assertEqual(stripe_order["provider"], "stripe")

        gw = PaymentGateway(Database(self._tmp.name))
        sig_s = gw.sign_payment(PaymentProvider.STRIPE, stripe_order["order_id"], "ch_test_001")
        paid_s = self.client.post(
            "/v1/payments/verify",
            headers=seeker_hdr,
            json={
                "booking_id": usd_booking["booking_id"],
                "provider_order_id": stripe_order["order_id"],
                "provider_payment_id": "ch_test_001",
                "signature": sig_s,
            },
        )
        self.assertEqual(paid_s.json()["status"], "PAID")
        verified_arrival = self.client.post(
            otp_path, headers=g_hdr, json={"otp_code": usd_booking["customer_otp"]}
        )
        self.assertEqual(verified_arrival.status_code, 200)
        self.assertEqual(verified_arrival.json()["status"], "ARRIVED")
        self.assertIsNone(verified_arrival.json()["customer_otp"])
        with db.connection() as conn:
            consumed_otp = conn.execute(
                "SELECT otp_code, otp_hash, otp_verified_at FROM bookings WHERE booking_id = ?",
                (usd_booking["booking_id"],),
            ).fetchone()
            self.assertEqual(consumed_otp["otp_code"], "")
            self.assertIsNone(consumed_otp["otp_hash"])
            self.assertTrue(consumed_otp["otp_verified_at"])

        # Book Temple Sankalp in INR -> routes to Razorpay
        inr_booking = self.client.post(
            "/v1/guruji/book",
            headers=seeker_hdr,
            json={
                "puja_id": "rudrabhishek",
                "delivery_mode": "TEMPLE_SANKALP",
                "currency": "INR",
                "address": "Global Sankalp",
                "temple_location": "Kashi Vishwanath",
            },
        ).json()
        self.assertEqual(inr_booking["payment_provider"], "razorpay")
        rzp_order = self.client.post(
            "/v1/payments/create-order", headers=seeker_hdr, json={"booking_id": inr_booking["booking_id"]}
        ).json()
        self.assertEqual(rzp_order["provider"], "razorpay")

        # Encrypted Birth Profile persisted in DB
        prof = self.client.post(
            "/v1/profiles",
            headers=seeker_hdr,
            json={
                "label": "My Birth Chart",
                "pii": {
                    "full_name": "Alex Rivera",
                    "birth_date": "1994-06-15",
                    "birth_time": "09:15",
                    "birth_place": "New York, USA",
                    "timezone": "America/New_York",
                    "latitude": 40.7128,
                    "longitude": -74.0060,
                },
            },
        ).json()
        loaded = self.client.get(f"/v1/profiles/{prof['profile_id']}", headers=seeker_hdr)
        self.assertEqual(loaded.json()["full_name"], "Alex Rivera")

        # Habit Tracker + Calendar .ics export + GDPR export/delete
        habit = self.client.post(
            "/v1/habits",
            headers=seeker_hdr,
            json={"title": "Morning breathwork", "planet_focus": "Moon", "target_days": 21},
        ).json()
        checked = self.client.post(f"/v1/habits/{habit['habit_id']}/checkin", headers=seeker_hdr).json()
        self.assertEqual(checked["completed_days"], 1)

        ics_res = self.client.get("/v1/calendar/muhurat.ics", params={"date": "20261224", "start": "0630", "end": "0715"})
        self.assertEqual(ics_res.status_code, 200)
        self.assertIn("BEGIN:VCALENDAR", ics_res.text)

        import hashlib
        seeker_id = seeker_res.json()["user"]["user_id"]
        db = Database(self._tmp.name)
        email_rate_key = hashlib.sha256(b"login:global@example.com").hexdigest()
        with db.connection() as conn:
            conn.execute(
                "INSERT INTO payment_events (event_pk, provider, provider_event_id, event_type, booking_id, received_at, payload_sha256) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("evt_privacy_1", "stripe", "evt_privacy_1", "payment_intent.succeeded", usd_booking["booking_id"], "2026-12-23T00:00:00+00:00", "a" * 64),
            )
            conn.execute(
                "INSERT INTO audit_logs (log_id, actor_user_id, action, target_id, created_at) VALUES (?, ?, ?, ?, ?)",
                ("audit_privacy_1", seeker_id, "booking_paid", usd_booking["booking_id"], "2026-12-23T00:00:00+00:00"),
            )
            conn.execute(
                "INSERT INTO ai_usage (user_id, usage_date, request_count, created_at) VALUES (?, ?, ?, ?)",
                (seeker_id, "2026-12-23", 3, "2026-12-23T00:00:00+00:00"),
            )
            conn.execute(
                "INSERT INTO api_rate_limits (rate_key, window_start, request_count, created_at) VALUES (?, ?, ?, ?)",
                (email_rate_key, 1892707200, 1, "2026-12-23T00:00:00+00:00"),
            )

        export = self.client.get("/v1/privacy/export", headers=seeker_hdr).json()
        self.assertEqual(len(export["bookings"]), 2)
        self.assertEqual(len(export["habits"]), 1)
        self.assertEqual(len(export["birth_profiles"]), 1)
        self.assertEqual(export["birth_profiles"][0]["birth_data"]["full_name"], "Alex Rivera")
        self.assertIn("booking_paid", [row["action"] for row in export["account_activity"]])
        self.assertEqual(len(export["payment_events"]), 1)
        self.assertEqual(export["ai_usage"][0]["request_count"], 3)

        # Account erasure requires a fresh password challenge, not just a bearer token.
        self.assertEqual(self.client.delete("/v1/privacy/account", headers=seeker_hdr).status_code, 422)
        wrong_password = self.client.request(
            "DELETE", "/v1/privacy/account", headers=seeker_hdr,
            json={"current_password": "incorrect-password"},
        )
        self.assertEqual(wrong_password.status_code, 403)
        erased = self.client.request(
            "DELETE", "/v1/privacy/account", headers=seeker_hdr,
            json={"current_password": "Password123!"},
        )
        self.assertEqual(erased.json()["status"], "deleted")
        # The previously valid access token must stop working immediately after erasure.
        self.assertEqual(self.client.get("/v1/privacy/export", headers=seeker_hdr).status_code, 401)
        with db.connection() as conn:
            self.assertIsNone(conn.execute("SELECT user_id FROM users WHERE user_id = ?", (seeker_id,)).fetchone())
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM bookings WHERE user_id = ?", (seeker_id,)).fetchone()["n"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM birth_profiles WHERE user_id = ?", (seeker_id,)).fetchone()["n"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM habits WHERE user_id = ?", (seeker_id,)).fetchone()["n"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM ai_usage WHERE user_id = ?", (seeker_id,)).fetchone()["n"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM audit_logs WHERE actor_user_id = ?", (seeker_id,)).fetchone()["n"], 0)
            self.assertIsNone(conn.execute("SELECT booking_id FROM payment_events WHERE event_pk = ?", ("evt_privacy_1",)).fetchone()["booking_id"])
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM api_rate_limits WHERE rate_key = ?", (email_rate_key,)).fetchone()["n"], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM audit_logs WHERE action = 'user_account_erased'").fetchone()["n"], 1)


if __name__ == "__main__":
    unittest.main()


class TestNovelEngines(unittest.TestCase):
    def test_cross_tradition_bayesian_and_proof_of_ritual(self) -> None:
        from astro_ai.novel_engine import (
            CalibrationRequest,
            ProofOfRitualRequest,
            compute_bayesian_calibration,
            compute_cross_tradition_consensus,
            generate_proof_of_ritual,
        )
        consensus = compute_cross_tradition_consensus(
            ChartRequest(birth_date="1994-06-15", birth_time="09:15", latitude=40.71, longitude=-74.00, timezone="America/New_York")
        )
        self.assertTrue(0.0 <= consensus.alignment_score <= 1.0)
        cal = compute_bayesian_calibration(CalibrationRequest(category="Career", hits=8, misses=2))
        self.assertGreater(cal.posterior_mean_confidence, 0.6)
        self.assertEqual(cal.reliability_tier, "High Alignment")
        with self.assertRaises(ValueError):
            compute_bayesian_calibration(CalibrationRequest(category="Career", hits=-1, misses=0))
        por = generate_proof_of_ritual(
            ProofOfRitualRequest(
                booking_id="b-123",
                sankalp_name_hash="abc123",
                guruji_id="g-01",
                temple_or_location="Kashi Vishwanath",
                video_sha256="deadbeef",
                latitude=25.3109,
                longitude=83.0107,
            )
        )
        self.assertEqual(len(por.merkle_root_sha256), 64)
        self.assertEqual(por.verification_status, "UNVERIFIED_MANIFEST")

    def test_unvalidated_muhurat_and_rectification_are_not_available(self) -> None:
        from astro_ai.novel_engine import (
            BirthTimeRectificationRequest,
            DecisionWindowRequest,
            LifeMilestone,
            rectify_birth_time,
            simulate_decision_windows,
        )
        chart = generate_chart(
            ChartRequest(birth_date="1994-06-15", birth_time="09:15", latitude=40.71, longitude=-74.00, timezone="America/New_York")
        )
        with self.assertRaises(NotImplementedError):
            simulate_decision_windows(
                DecisionWindowRequest(event_type="business_launch", start_date="2026-12-24", days=14, birth_chart=chart)
            )
        with self.assertRaises(NotImplementedError):
            rectify_birth_time(
                BirthTimeRectificationRequest(
                    birth_date="1994-06-15",
                    window_start_hhmm="07:00",
                    window_end_hhmm="11:00",
                    latitude=40.71,
                    longitude=-74.00,
                    timezone="America/New_York",
                    milestones=[
                        LifeMilestone(category="career", year=2021),
                        LifeMilestone(category="relocation", year=2023),
                    ],
                )
            )


class TestSecurityAuthorizationHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.fx_patcher = patch("astro_ai.payments.get_fx_rates", return_value={
            "USD": 1.0, "INR": 83.0, "GBP": 0.78, "EUR": 0.91,
            "CAD": 1.36, "AUD": 1.50, "SGD": 1.33
        })
        self.fx_patcher.start()
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.client = TestClient(create_app(db_path=self._tmp.name))
        self.user_a = self._register("owner@example.com")
        self.user_b = self._register("other@example.com")
        self.headers_a = {"Authorization": f"Bearer {self.user_a['access_token']}"}
        self.headers_b = {"Authorization": f"Bearer {self.user_b['access_token']}"}

    def tearDown(self) -> None:
        self.fx_patcher.stop()
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def _register(self, email: str) -> dict:
        response = self.client.post(
            "/v1/auth/register",
            json={"email": email, "full_name": "Test User", "password": "Password123!", "preferred_timezone": "Asia/Kolkata"},
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_public_admin_bootstrap_email_never_promotes_registrant(self) -> None:
        from unittest.mock import patch
        with patch.dict(os.environ, {"ADMIN_BOOTSTRAP_EMAIL": "ops@example.com"}):
            app = create_app(db_path=self._tmp.name)
            client = TestClient(app)
            response = client.post(
                "/v1/auth/register",
                json={"email": "ops@example.com", "full_name": "Unverified", "password": "Password123!", "preferred_timezone": "Asia/Kolkata"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["role"], "seeker")

    def test_prediction_outcome_is_owner_scoped(self) -> None:
        prediction = self.client.post(
            "/v1/journal/predictions",
            headers=self.headers_a,
            json={"category": "career", "statement": "A test prediction"},
        ).json()
        path = f"/v1/journal/predictions/{prediction['prediction_id']}/outcome"
        payload = {"accurate": True, "notes": "test"}
        self.assertEqual(self.client.post(path, headers=self.headers_b, json=payload).status_code, 404)
        self.assertEqual(self.client.post(path, headers=self.headers_a, json=payload).status_code, 200)

    def test_booking_mutation_and_payment_verification_are_owner_scoped(self) -> None:
        booking_response = self.client.post(
            "/v1/guruji/book",
            headers=self.headers_a,
            json={
                "puja_id": "rudrabhishek",
                "delivery_mode": "TEMPLE_SANKALP",
                "currency": "INR",
                "address": "Test address",
                "temple_location": "Kashi Vishwanath",
            },
        )
        self.assertEqual(booking_response.status_code, 200)
        booking = booking_response.json()
        self.assertNotIn("otp_code", booking)

        status_path = f"/v1/guruji/bookings/{booking['booking_id']}/status"
        self.assertEqual(
            self.client.post(status_path, headers=self.headers_b, json={"status": "CANCELLED"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(status_path, headers=self.headers_a, json={"status": "COMPLETED"}).status_code,
            403,
        )

        order_response = self.client.post(
            "/v1/payments/create-order",
            headers=self.headers_a,
            json={"booking_id": booking["booking_id"]},
        )
        self.assertEqual(order_response.status_code, 200)
        order = order_response.json()
        gateway = PaymentGateway(Database(self._tmp.name))
        signature = gateway.sign_payment(PaymentProvider.RAZORPAY, order["order_id"], "pay_cross_user")
        verify_response = self.client.post(
            "/v1/payments/verify",
            headers=self.headers_b,
            json={
                "booking_id": booking["booking_id"],
                "provider_order_id": order["order_id"],
                "provider_payment_id": "pay_cross_user",
                "signature": signature,
            },
        )
        self.assertEqual(verify_response.status_code, 403)

    def test_deleted_account_token_is_rejected(self) -> None:
        response = self.client.request("DELETE", "/v1/privacy/account", headers=self.headers_a, json={"current_password": "Password123!"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/v1/auth/me", headers=self.headers_a).status_code, 401)

    def test_pii_vault_requires_configured_key_in_production(self) -> None:
        from unittest.mock import patch
        with patch.dict(os.environ, {"ENV": "production"}, clear=True):
            with self.assertRaises(RuntimeError):
                PIIVault()


class TestProductionPaymentSafety(unittest.TestCase):
    def test_production_requires_secrets_only_when_live_payments_are_enabled(self) -> None:
        from unittest.mock import patch
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            db_path = tmp.name
        try:
            with patch.dict(os.environ, {"ENV": "production", "RAZORPAY_LIVE_API": "1"}, clear=True):
                with self.assertRaises(RuntimeError):
                    PaymentGateway(Database(db_path))
            with patch.dict(os.environ, {"ENV": "production", "RAZORPAY_LIVE_API": "0", "STRIPE_LIVE_API": "0"}, clear=True):
                gateway = PaymentGateway(Database(db_path))
                self.assertFalse(gateway.razorpay_key_id)
                self.assertFalse(gateway.stripe_publishable_key)
        finally:
            if os.path.exists(db_path):
                os.remove(db_path)


@unittest.skipUnless(os.environ.get("DATABASE_URL"), "PostgreSQL integration test requires DATABASE_URL")
class TestPostgreSQLPersistence(unittest.TestCase):
    def test_postgres_user_write_read_and_delete(self) -> None:
        from uuid import uuid4
        db = Database()
        email = f"postgres-{uuid4().hex}@example.com"
        auth = AuthService(db)
        registered = auth.register(
            __import__("astro_ai.auth", fromlist=["RegisterRequest"]).RegisterRequest(
                email=email, full_name="PostgreSQL Test", password="StrongTestPassword123!", preferred_timezone="Asia/Kolkata"
            )
        )
        with db.connection() as conn:
            row = conn.execute("SELECT email, role FROM users WHERE user_id = ?", (registered.user.user_id,)).fetchone()
            self.assertEqual(row["email"], email)
            self.assertEqual(row["role"], "seeker")
            conn.execute("DELETE FROM users WHERE user_id = ?", (registered.user.user_id,))
        with db.connection() as conn:
            self.assertIsNone(conn.execute("SELECT user_id FROM users WHERE user_id = ?", (registered.user.user_id,)).fetchone())


class TestPaymentWebhookReconciliation(unittest.TestCase):
    def setUp(self) -> None:
        self.fx_patcher = patch("astro_ai.payments.get_fx_rates", return_value={
            "USD": 1.0, "INR": 83.0, "GBP": 0.78, "EUR": 0.91,
            "CAD": 1.36, "AUD": 1.50, "SGD": 1.33
        })
        self.fx_patcher.start()
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.client = TestClient(create_app(db_path=self._tmp.name))
        registered = self.client.post(
            "/v1/auth/register",
            json={"email": "webhook-owner@example.com", "full_name": "Webhook Owner", "password": "Password123!", "preferred_timezone": "Asia/Kolkata"},
        ).json()
        self.headers = {"Authorization": f"Bearer {registered['access_token']}"}
        self.gateway = PaymentGateway(Database(self._tmp.name))

    def tearDown(self) -> None:
        self.fx_patcher.stop()
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def _create_booking_and_order(self, currency: str) -> tuple[dict, dict]:
        booking = self.client.post(
            "/v1/guruji/book",
            headers=self.headers,
            json={
                "puja_id": "rudrabhishek",
                "delivery_mode": "TEMPLE_SANKALP",
                "currency": currency,
                "address": "Webhook test",
                "temple_location": "Kashi Vishwanath",
            },
        ).json()
        order = self.client.post(
            "/v1/payments/create-order",
            headers=self.headers,
            json={"booking_id": booking["booking_id"]},
        ).json()
        return booking, order

    def test_stripe_signed_webhook_marks_booking_paid_and_is_idempotent(self) -> None:
        booking, order = self._create_booking_and_order("USD")
        payload = {
            "id": "evt_stripe_paid_001",
            "type": "payment_intent.succeeded",
            "data": {
                "object": {
                    "id": order["order_id"],
                    "amount": order["amount_minor"],
                    "amount_received": order["amount_minor"],
                    "currency": "usd",
                    "metadata": {"booking_id": booking["booking_id"]},
                }
            },
        }
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        timestamp = int(time.time())
        signed = f"{timestamp}.".encode("ascii") + body
        signature = hmac.new(self.gateway.stripe_webhook_secret.encode(), signed, hashlib.sha256).hexdigest()
        headers = {"Stripe-Signature": f"t={timestamp},v1={signature}"}

        first = self.client.post("/v1/payments/webhook/stripe", content=body, headers=headers)
        second = self.client.post("/v1/payments/webhook/stripe", content=body, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["status"], "paid")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["status"], "duplicate")
        with self.gateway._db.connection() as conn:
            row = conn.execute(
                "SELECT payment_status FROM bookings WHERE booking_id = ?", (booking["booking_id"],)
            ).fetchone()
            self.assertEqual(row["payment_status"], "PAID")

    def test_razorpay_signed_webhook_checks_amount_and_marks_paid(self) -> None:
        booking, order = self._create_booking_and_order("INR")
        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_razorpay_paid_001",
                        "order_id": order["order_id"],
                        "amount": order["amount_minor"],
                        "currency": "INR",
                        "notes": {"booking_id": booking["booking_id"]},
                    }
                }
            },
        }
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        signature = hmac.new(self.gateway.razorpay_webhook_secret.encode(), body, hashlib.sha256).hexdigest()
        response = self.client.post(
            "/v1/payments/webhook/razorpay",
            content=body,
            headers={"X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": "evt_rzp_001"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "paid")

    def test_invalid_stripe_signature_is_rejected(self) -> None:
        response = self.client.post(
            "/v1/payments/webhook/stripe",
            content=b'{"id":"evt_bad","type":"payment_intent.succeeded","data":{"object":{}}}',
            headers={"Stripe-Signature": "t=1,v1=invalid"},
        )
        self.assertEqual(response.status_code, 400)

    def test_oversized_webhook_is_rejected_before_payload_processing(self) -> None:
        response = self.client.post(
            "/v1/payments/webhook/stripe",
            content=b"x" * (1_048_576 + 1),
            headers={"Stripe-Signature": "t=1,v1=invalid"},
        )
        self.assertEqual(response.status_code, 413)


class TestXalenEphemerisGoldenVectors(unittest.TestCase):
    def test_j2000_tropical_sun_and_moon_reference_positions(self) -> None:
        import xalen
        jd = xalen.julian_day(2000, 1, 1, 12.0)
        sun = xalen.planet_longitude(jd, 0)
        moon = xalen.planet_longitude(jd, 1)
        # JPL Horizons DE440 J2000 spot-check values published in XALEN's accuracy report.
        self.assertAlmostEqual(sun, 280.3689, delta=0.002)
        self.assertAlmostEqual(moon, 223.3238, delta=0.002)

    def test_daylight_saving_ambiguous_and_nonexistent_birth_times(self) -> None:
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            generate_chart(ChartRequest(
                birth_date="2024-11-03", birth_time="01:30", latitude=40.7,
                longitude=-74.0, timezone="America/New_York",
            ))
        first = generate_chart(ChartRequest(
            birth_date="2024-11-03", birth_time="01:30", latitude=40.7,
            longitude=-74.0, timezone="America/New_York", fold=0,
        ))
        second = generate_chart(ChartRequest(
            birth_date="2024-11-03", birth_time="01:30", latitude=40.7,
            longitude=-74.0, timezone="America/New_York", fold=1,
        ))
        self.assertNotEqual(first.utc_timestamp, second.utc_timestamp)
        with self.assertRaisesRegex(ValueError, "does not exist"):
            generate_chart(ChartRequest(
                birth_date="2024-03-10", birth_time="02:30", latitude=40.7,
                longitude=-74.0, timezone="America/New_York",
            ))

    def test_vedic_house_system_is_explicitly_whole_sign(self) -> None:
        with self.assertRaisesRegex(ValueError, "Whole Sign"):
            generate_chart(ChartRequest(
                birth_date="1994-06-15", birth_time="09:15", latitude=19.076,
                longitude=72.8777, timezone="Asia/Kolkata", tradition=ChartTradition.VEDIC,
                house_system="placidus",
            ))


class TestPaymentWebhookEdgeCases(unittest.TestCase):
    """Regression coverage for payment webhook reconciliation edge cases."""

    def setUp(self) -> None:
        self.fx_patcher = patch("astro_ai.payments.get_fx_rates", return_value={
            "USD": 1.0, "INR": 83.0, "GBP": 0.78, "EUR": 0.91,
            "CAD": 1.36, "AUD": 1.50, "SGD": 1.33
        })
        self.fx_patcher.start()
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.client = TestClient(create_app(db_path=self._tmp.name))
        registered = self.client.post(
            "/v1/auth/register",
            json={"email": "webhook-edge@example.com", "full_name": "Webhook Edge", "password": "Password123!", "preferred_timezone": "Asia/Kolkata"},
        ).json()
        self.headers = {"Authorization": f"Bearer {registered['access_token']}"}
        self.gateway = PaymentGateway(Database(self._tmp.name))

    def tearDown(self) -> None:
        self.fx_patcher.stop()
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def _booking_order(self) -> tuple[dict, dict]:
        booking = self.client.post(
            "/v1/guruji/book", headers=self.headers,
            json={"puja_id": "rudrabhishek", "delivery_mode": "TEMPLE_SANKALP",
                  "currency": "USD", "address": "Webhook edge test",
                  "temple_location": "Kashi Vishwanath"},
        ).json()
        order = self.client.post(
            "/v1/payments/create-order", headers=self.headers,
            json={"booking_id": booking["booking_id"]},
        ).json()
        return booking, order

    def _stripe_event(self, booking: dict, order: dict, event_id: str,
                      event_type: str, *, amount: int | None = None) -> tuple[bytes, dict]:
        payload = {
            "id": event_id,
            "type": event_type,
            "data": {"object": {
                "id": order["order_id"],
                "amount": order["amount_minor"] if amount is None else amount,
                "amount_received": order["amount_minor"] if amount is None else amount,
                "currency": "usd",
                "metadata": {"booking_id": booking["booking_id"]},
            }},
        }
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        timestamp = int(time.time())
        signed = f"{timestamp}.".encode("ascii") + body
        signature = hmac.new(
            self.gateway.stripe_webhook_secret.encode(), signed, hashlib.sha256
        ).hexdigest()
        return body, {"Stripe-Signature": f"t={timestamp},v1={signature}"}

    def test_amount_mismatch_is_rejected_without_mutating_booking(self) -> None:
        booking, order = self._booking_order()
        body, headers = self._stripe_event(
            booking, order, "evt_amount_mismatch", "payment_intent.succeeded",
            amount=order["amount_minor"] + 1,
        )
        response = self.client.post("/v1/payments/webhook/stripe", content=body, headers=headers)
        self.assertEqual(response.status_code, 400)
        with self.gateway._db.connection() as conn:
            row = conn.execute(
                "SELECT payment_status FROM bookings WHERE booking_id = ?",
                (booking["booking_id"],),
            ).fetchone()
            event = conn.execute(
                "SELECT event_pk FROM payment_events WHERE provider_event_id = ?",
                ("evt_amount_mismatch",),
            ).fetchone()
        self.assertEqual(row["payment_status"], "PENDING")
        self.assertIsNone(event)

    def test_payment_failure_after_success_does_not_downgrade_paid_booking(self) -> None:
        booking, order = self._booking_order()
        success_body, success_headers = self._stripe_event(
            booking, order, "evt_success_before_failure", "payment_intent.succeeded"
        )
        success = self.client.post(
            "/v1/payments/webhook/stripe", content=success_body, headers=success_headers
        )
        self.assertEqual(success.status_code, 200)
        failure_body, failure_headers = self._stripe_event(
            booking, order, "evt_failure_after_success", "payment_intent.payment_failed"
        )
        failure = self.client.post(
            "/v1/payments/webhook/stripe", content=failure_body, headers=failure_headers
        )
        self.assertEqual(failure.status_code, 200)
        self.assertEqual(failure.json()["status"], "already_paid")
        with self.gateway._db.connection() as conn:
            row = conn.execute(
                "SELECT payment_status FROM bookings WHERE booking_id = ?",
                (booking["booking_id"],),
            ).fetchone()
        self.assertEqual(row["payment_status"], "PAID")

    def test_conflicting_razorpay_payment_id_is_rejected(self) -> None:
        booking, order = self._booking_order_for_inr()
        first_body, first_headers = self._razorpay_event(
            booking, order, "evt_rzp_first", "pay_first_success"
        )
        first = self.client.post(
            "/v1/payments/webhook/razorpay", content=first_body, headers=first_headers
        )
        self.assertEqual(first.status_code, 200)
        second_body, second_headers = self._razorpay_event(
            booking, order, "evt_rzp_conflict", "pay_conflicting_success"
        )
        second = self.client.post(
            "/v1/payments/webhook/razorpay", content=second_body, headers=second_headers
        )
        self.assertEqual(second.status_code, 400)
        with self.gateway._db.connection() as conn:
            row = conn.execute(
                "SELECT payment_status, provider_payment_id FROM bookings WHERE booking_id = ?",
                (booking["booking_id"],),
            ).fetchone()
        self.assertEqual(row["payment_status"], "PAID")
        self.assertEqual(row["provider_payment_id"], "pay_first_success")

    def _booking_order_for_inr(self) -> tuple[dict, dict]:
        booking = self.client.post(
            "/v1/guruji/book", headers=self.headers,
            json={"puja_id": "rudrabhishek", "delivery_mode": "TEMPLE_SANKALP",
                  "currency": "INR", "address": "Webhook edge test",
                  "temple_location": "Kashi Vishwanath"},
        ).json()
        order = self.client.post(
            "/v1/payments/create-order", headers=self.headers,
            json={"booking_id": booking["booking_id"]},
        ).json()
        return booking, order

    def _razorpay_event(self, booking: dict, order: dict, event_id: str,
                        payment_id: str) -> tuple[bytes, dict]:
        payload = {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {
                "id": payment_id, "order_id": order["order_id"],
                "amount": order["amount_minor"], "currency": "INR",
                "notes": {"booking_id": booking["booking_id"]},
            }}},
        }
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        signature = hmac.new(
            self.gateway.razorpay_webhook_secret.encode(), body, hashlib.sha256
        ).hexdigest()
        return body, {
            "X-Razorpay-Signature": signature,
            "X-Razorpay-Event-Id": event_id,
        }
