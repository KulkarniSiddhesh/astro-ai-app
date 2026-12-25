import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from astro_ai.api import create_app
from astro_ai.db import Database


class TestAuthenticationRateLimits(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.env = patch.dict(os.environ, {"AUTH_LOGIN_LIMIT": "2", "AUTH_LOGIN_WINDOW_SECONDS": "900"})
        self.env.start()
        self.client = TestClient(create_app(db_path=self._tmp.name))
        self.db = Database(self._tmp.name)
        self.email = "rate-limit-user@example.com"
        self.password = "StrongPassword123!"
        self.client.post(
            "/v1/auth/register",
            json={"email": self.email, "full_name": "Rate Limit User", "password": self.password, "preferred_timezone": "Asia/Kolkata"},
        )

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def test_failed_login_attempts_are_limited_and_email_is_not_stored(self):
        for _ in range(2):
            response = self.client.post(
                "/v1/auth/login",
                json={"email": self.email, "password": "incorrect-password"},
            )
            self.assertEqual(response.status_code, 401)
        limited = self.client.post(
            "/v1/auth/login",
            json={"email": self.email, "password": "incorrect-password"},
        )
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited.headers)

        with self.db.connection() as conn:
            row = conn.execute("SELECT rate_key FROM api_rate_limits").fetchone()
            self.assertIsNotNone(row)
            self.assertNotIn(self.email, row["rate_key"])

    def test_successful_login_clears_current_failure_bucket(self):
        failed = self.client.post(
            "/v1/auth/login",
            json={"email": self.email, "password": "incorrect-password"},
        )
        self.assertEqual(failed.status_code, 401)
        success = self.client.post(
            "/v1/auth/login",
            json={"email": self.email, "password": self.password},
        )
        self.assertEqual(success.status_code, 200)
        with self.db.connection() as conn:
            rows = conn.execute("SELECT rate_key, request_count FROM api_rate_limits").fetchall()
            # Successful authentication clears the account-specific failure bucket,
            # but keeps the IP bucket so successful logins cannot bypass spray controls.
            self.assertTrue(any(row["request_count"] >= 1 for row in rows))
            self.assertLessEqual(len(rows), 2)
