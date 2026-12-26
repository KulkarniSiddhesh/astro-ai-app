import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from astro_ai.api import create_app
from astro_ai.auth import AuthService, LoginRequest
from astro_ai.db import Database


class TestPasswordRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.env = patch.dict(os.environ, {"JWT_SECRET_KEY": "test-password-reset-secret"})
        self.env.start()
        self.client = TestClient(create_app(db_path=self.tmp.name))
        self.db = Database(self.tmp.name)
        self.auth = AuthService(self.db)
        self.email = "reset-user@example.com"
        self.password = "OriginalStrongPassword123!"
        response = self.client.post("/v1/auth/register", json={
            "email": self.email, "full_name": "Reset User",
            "password": self.password, "preferred_timezone": "Asia/Kolkata"
        })
        self.assertEqual(response.status_code, 200)
        self.original_token = response.json()["access_token"]

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def headers(self, token):
        return {"Authorization": f"Bearer {token}"}

    def test_reset_request_has_generic_response_and_never_returns_token(self):
        known = self.client.post("/v1/auth/password-reset/request", json={"email": self.email})
        unknown = self.client.post("/v1/auth/password-reset/request", json={"email": "missing@example.com"})
        self.assertEqual(known.status_code, 200)
        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(known.json(), unknown.json())
        self.assertNotIn("token", known.text.lower())

    def test_reset_token_is_hashed_single_use_and_revokes_sessions(self):
        issued = self.auth.create_password_reset(self.email)
        self.assertIsNotNone(issued)
        raw_token, _ = issued
        with self.db.connection() as conn:
            row = conn.execute("SELECT token_hash FROM password_reset_tokens").fetchone()
        self.assertNotEqual(row["token_hash"], raw_token)
        self.assertEqual(len(row["token_hash"]), 64)

        response = self.client.post("/v1/auth/password-reset/complete", json={
            "token": raw_token, "new_password": "ReplacementStrongPassword123!"
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/v1/auth/me", headers=self.headers(self.original_token)).status_code, 401)
        replay = self.client.post("/v1/auth/password-reset/complete", json={
            "token": raw_token, "new_password": "AnotherReplacementPassword123!"
        })
        self.assertEqual(replay.status_code, 400)
        login = self.client.post("/v1/auth/login", json={
            "email": self.email, "password": "ReplacementStrongPassword123!"
        })
        self.assertEqual(login.status_code, 200)

    def test_expired_and_unknown_tokens_are_rejected(self):
        issued = self.auth.create_password_reset(self.email)
        raw_token, _ = issued
        with self.db.connection() as conn:
            conn.execute("UPDATE password_reset_tokens SET expires_at = ?",
                         ("2000-01-01T00:00:00+00:00",))
        self.assertFalse(self.auth.reset_password(raw_token, "ReplacementStrongPassword123!"))
        self.assertFalse(self.auth.reset_password("not-a-real-reset-token-value", "ReplacementStrongPassword123!"))

    def test_new_reset_invalidates_previous_outstanding_token(self):
        first = self.auth.create_password_reset(self.email)[0]
        second = self.auth.create_password_reset(self.email)[0]
        self.assertFalse(self.auth.reset_password(first, "ReplacementStrongPassword123!"))
        self.assertTrue(self.auth.reset_password(second, "ReplacementStrongPassword123!"))


if __name__ == "__main__":
    unittest.main()
