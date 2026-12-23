import os
import tempfile
import unittest
from fastapi.testclient import TestClient

from astro_ai.security import BirthPII, PIIVault, sanitize_for_llm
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
        self.assertEqual(vedic.ayanamsha, "Lahiri")
        self.assertEqual(western.ayanamsha, "Tropical (0.0°)")
        self.assertEqual(len(vedic.planets), 9)
        self.assertEqual(len(western.houses), 12)
        with self.assertRaises(ValueError):
            generate_chart(
                ChartRequest(birth_date="1994-06-15", birth_time="09:15", latitude=0, longitude=0, timezone="Invalid/Zone")
            )

    def test_synastry_ics_and_ai_circuit_breaker(self) -> None:
        c1 = generate_chart(ChartRequest(birth_date="1994-06-15", birth_time="09:15", latitude=40.7, longitude=-74.0))
        c2 = generate_chart(ChartRequest(birth_date="1992-03-10", birth_time="14:00", latitude=51.5, longitude=-0.1))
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
        self.app = create_app(db_path=self._tmp.name)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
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
            json={"email": "ops@astroai.global", "full_name": "Ops Admin", "password": "Password123!"},
        )
        AuthService(Database(self._tmp.name)).promote_to_admin("ops@astroai.global")
        admin_login = self.client.post(
            "/v1/auth/login", json={"email": "ops@astroai.global", "password": "Password123!"}
        ).json()
        admin_hdr = {"Authorization": f"Bearer {admin_login['access_token']}"}

        # Global Guruji onboarding (London) + Admin KYC verification
        g_user = self.client.post(
            "/v1/auth/register",
            json={"email": "priest.uk@astroai.global", "full_name": "Pandit Sharma", "password": "Password123!"},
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
        self.assertIn("https://epuja.astroai.global/live/", usd_booking["meeting_url"])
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

        # Book Temple Sankalp in INR -> routes to Razorpay
        inr_booking = self.client.post(
            "/v1/guruji/book",
            headers=seeker_hdr,
            json={
                "puja_id": "rudrabhishek",
                "delivery_mode": "TEMPLE_SANKALP",
                "currency": "INR",
                "address": "Global Sankalp",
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

        ics_res = self.client.get("/v1/calendar/muhurat.ics")
        self.assertEqual(ics_res.status_code, 200)
        self.assertIn("BEGIN:VCALENDAR", ics_res.text)

        export = self.client.get("/v1/privacy/export", headers=seeker_hdr).json()
        self.assertEqual(len(export["bookings"]), 2)
        self.assertEqual(len(export["habits"]), 1)
        self.assertEqual(self.client.delete("/v1/privacy/account", headers=seeker_hdr).json()["status"], "deleted")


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
        self.assertEqual(por.verification_status, "TAMPER_EVIDENT_SIGNED")

    def test_decision_window_simulator_and_btr(self) -> None:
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
        dw = simulate_decision_windows(
            DecisionWindowRequest(event_type="business_launch", start_date="2026-12-24", days=14, birth_chart=chart)
        )
        self.assertEqual(len(dw.top_windows), 3)
        self.assertGreaterEqual(dw.top_windows[0].score, dw.top_windows[1].score)

        btr = rectify_birth_time(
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
        self.assertGreaterEqual(btr.confidence_score, 0.55)
        self.assertGreaterEqual(len(btr.candidates), 1)
