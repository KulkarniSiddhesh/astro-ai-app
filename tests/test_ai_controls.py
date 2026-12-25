import os
import tempfile
import unittest
from fastapi.testclient import TestClient

from astro_ai.ai_orchestrator import GroundedAIOrchestrator
from astro_ai.api import create_app
from astro_ai.security import sanitize_for_llm, sanitize_user_question


class TestAIPrivacyControls(unittest.TestCase):
    def test_chart_context_uses_allowlist(self):
        safe = sanitize_for_llm({
            "tradition": "vedic",
            "lagna_sign": "Aries",
            "email": "not-forwarded",
            "latitude": 19.07,
            "birth_profiles": [{"full_name": "not-forwarded"}],
            "planets": [
                {"planet": "Sun", "sign": "Leo", "degree_in_sign": 4.2,
                 "longitude": 124.2, "house": 5, "phone": "not-forwarded"},
                {"planet": "Unknown", "sign": "Leo", "house": 1},
            ],
            "houses": {"1": "Aries", "2": "not-a-sign"},
        })
        self.assertEqual(safe["lagna_sign"], "Aries")
        self.assertNotIn("email", safe)
        self.assertNotIn("latitude", safe)
        self.assertNotIn("birth_profiles", safe)
        self.assertNotIn("phone", safe["planets"][0])
        self.assertEqual(len(safe["planets"]), 1)
        self.assertEqual(safe["houses"], {"1": "Aries"})

    def test_question_redacts_email_phone_and_url(self):
        sanitized = sanitize_user_question(
            "Reach me at person@example.com, +1 415 555 1212, https://example.com/private"
        )
        self.assertNotIn("person@example.com", sanitized)
        self.assertNotIn("415 555 1212", sanitized)
        self.assertNotIn("https://example.com", sanitized)
        self.assertIn("[redacted", sanitized)

    def test_circuit_breaker_skips_primary_after_threshold(self):
        calls = {"primary": 0, "fallback": 0}

        def fail(_question, _context):
            calls["primary"] += 1
            raise RuntimeError("provider unavailable")

        def fallback(_question, _context):
            calls["fallback"] += 1
            return "grounded fallback"

        orchestrator = GroundedAIOrchestrator(fail, fallback, failure_threshold=2, open_seconds=60)
        context = {"tradition": "vedic", "lagna_sign": "Aries", "sun_sign": "Leo", "moon_sign": "Taurus"}
        for _ in range(3):
            self.assertEqual(orchestrator.ask("What themes should I reflect on?", context).provider, "fallback-llm")
        self.assertEqual(calls["primary"], 2)
        self.assertEqual(calls["fallback"], 3)


class TestAIUsageQuota(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.client = TestClient(create_app(db_path=self._tmp.name))
        registered = self.client.post(
            "/v1/auth/register",
            json={"email": "ai-user@example.com", "full_name": "AI User", "password": "Password123!", "preferred_timezone": "Asia/Kolkata"},
        ).json()
        self.headers = {"Authorization": f"Bearer {registered['access_token']}"}
        self.chart_request = {
            "birth_date": "1994-06-15", "birth_time": "09:15",
            "latitude": 19.076, "longitude": 72.8777, "timezone": "Asia/Kolkata",
            "tradition": "vedic",
        }

    def tearDown(self):
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def test_ai_requires_auth_and_enforces_daily_limit(self):
        payload = {"question": "What does my Moon sign suggest?", "chart": self.chart_request}
        self.assertEqual(self.client.post("/v1/ai/ask", json=payload).status_code, 401)
        for _ in range(20):
            response = self.client.post("/v1/ai/ask", headers=self.headers, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
        limited = self.client.post("/v1/ai/ask", headers=self.headers, json=payload)
        self.assertEqual(limited.status_code, 429)


class TestAIComputeAbuseControls(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch

        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.env = patch.dict(
            os.environ,
            {"JWT_SECRET_KEY": "test-ai-rate-secret", "AI_ASK_IP_LIMIT": "1"},
        )
        self.env.start()
        self.client = TestClient(create_app(db_path=self._tmp.name))
        registered = self.client.post(
            "/v1/auth/register",
            json={
                "email": "ai-limit@example.com",
                "full_name": "AI Limit",
                "password": "Password123!",
                "preferred_timezone": "Asia/Kolkata",
            },
        ).json()
        self.headers = {"Authorization": f"Bearer {registered['access_token']}"}
        self.payload = {
            "question": "What does my Moon sign suggest?",
            "chart": {
                "birth_date": "1994-06-15",
                "birth_time": "09:15",
                "latitude": 19.076,
                "longitude": 72.8777,
                "timezone": "Asia/Kolkata",
                "tradition": "vedic",
            },
        }

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def test_ai_ip_limit_blocks_before_second_chart_computation(self):
        from unittest.mock import patch
        import astro_ai.api as api_module

        with patch.object(api_module, "generate_chart", wraps=api_module.generate_chart) as generate:
            first = self.client.post(
                "/v1/ai/ask", headers=self.headers, json=self.payload
            )
            self.assertEqual(first.status_code, 200, first.text)
            second = self.client.post(
                "/v1/ai/ask", headers=self.headers, json=self.payload
            )
            self.assertEqual(second.status_code, 429, second.text)
            self.assertEqual(generate.call_count, 1)
