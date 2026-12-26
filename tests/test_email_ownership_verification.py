import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from astro_ai.api import create_app
from astro_ai.auth import AuthService
from astro_ai.db import Database


class TestEmailOwnershipVerification(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.env = patch.dict(os.environ, {"JWT_SECRET_KEY": "test-email-verification-secret"})
        self.env.start()
        self.client = TestClient(create_app(db_path=self.tmp.name))
        self.db = Database(self.tmp.name)
        self.auth = AuthService(self.db)
        self.tokens = {}
        for email in ("verify-a@example.com", "verify-b@example.com"):
            response = self.client.post("/v1/auth/register", json={
                "email": email, "full_name": "Verify User",
                "password": "StrongPassword123!", "preferred_timezone": "Asia/Kolkata"
            })
            self.assertEqual(response.status_code, 200)
            self.tokens[email] = response.json()["access_token"]

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def test_verification_token_is_hashed_single_use_and_scoped_to_owner(self):
        with self.db.connection() as conn:
            user = conn.execute("SELECT user_id FROM users WHERE email = ?", ("verify-a@example.com",)).fetchone()
        token = self.auth.create_email_verification(user["user_id"])
        self.assertIsNotNone(token)
        with self.db.connection() as conn:
            row = conn.execute("SELECT token_hash FROM email_verification_tokens").fetchone()
            self.assertNotEqual(row["token_hash"], token)
            self.assertEqual(len(row["token_hash"]), 64)
        self.assertTrue(self.auth.verify_email(token))
        self.assertFalse(self.auth.verify_email(token))
        with self.db.connection() as conn:
            verified = conn.execute("SELECT email_verified_at FROM users WHERE user_id = ?", (user["user_id"],)).fetchone()
        self.assertTrue(verified["email_verified_at"])

    def test_expired_token_is_rejected(self):
        with self.db.connection() as conn:
            user = conn.execute("SELECT user_id FROM users WHERE email = ?", ("verify-a@example.com",)).fetchone()
        token = self.auth.create_email_verification(user["user_id"])
        with self.db.connection() as conn:
            conn.execute("UPDATE email_verification_tokens SET expires_at = ?",
                         ("2000-01-01T00:00:00+00:00",))
        self.assertFalse(self.auth.verify_email(token))

    def test_new_token_invalidates_previous_token(self):
        with self.db.connection() as conn:
            user = conn.execute("SELECT user_id FROM users WHERE email = ?", ("verify-a@example.com",)).fetchone()
        first = self.auth.create_email_verification(user["user_id"])
        second = self.auth.create_email_verification(user["user_id"])
        self.assertFalse(self.auth.verify_email(first))
        self.assertTrue(self.auth.verify_email(second))

    def test_verification_does_not_change_another_account_or_revoke_sessions(self):
        with self.db.connection() as conn:
            user_a = conn.execute("SELECT user_id FROM users WHERE email = ?", ("verify-a@example.com",)).fetchone()
            user_b = conn.execute("SELECT user_id FROM users WHERE email = ?", ("verify-b@example.com",)).fetchone()
        token = self.auth.create_email_verification(user_a["user_id"])
        self.assertTrue(self.auth.verify_email(token))
        with self.db.connection() as conn:
            user_b_row = conn.execute("SELECT email_verified_at FROM users WHERE user_id = ?", (user_b["user_id"],)).fetchone()
            active_sessions = conn.execute("SELECT COUNT(*) AS n FROM auth_sessions WHERE revoked_at IS NULL").fetchone()
        self.assertIsNone(user_b_row["email_verified_at"])
        self.assertEqual(active_sessions["n"], 2)
        for access_token in self.tokens.values():
            self.assertEqual(self.client.get("/v1/auth/me", headers={"Authorization": "Bearer " + access_token}).status_code, 200)

    def test_public_completion_endpoint_rejects_unknown_token(self):
        response = self.client.post("/v1/auth/email-verification/complete", json={"token": "x" * 32})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
