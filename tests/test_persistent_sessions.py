import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from astro_ai.api import create_app
from astro_ai.db import Database


class TestPersistentSessionRevocation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.env = patch.dict(os.environ, {"JWT_SECRET_KEY": "test-session-secret"})
        self.env.start()
        self.client = TestClient(create_app(db_path=self._tmp.name))
        self.db = Database(self._tmp.name)
        self.email = "session-user@example.com"
        self.password = "StrongPassword123!"
        registered = self.client.post(
            "/v1/auth/register",
            json={
                "email": self.email,
                "full_name": "Session User",
                "password": self.password,
                "preferred_timezone": "Asia/Kolkata",
            },
        )
        self.assertEqual(registered.status_code, 200)
        self.first_token = registered.json()["access_token"]

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def _login(self):
        response = self.client.post(
            "/v1/auth/login",
            json={"email": self.email, "password": self.password},
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["access_token"]

    def _headers(self, token):
        return {"Authorization": f"Bearer {token}"}

    def test_registration_and_login_create_distinct_persisted_sessions(self):
        second_token = self._login()
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT session_id, user_id, revoked_at FROM auth_sessions ORDER BY created_at"
            ).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0]["session_id"], rows[1]["session_id"])
        self.assertTrue(all(row["user_id"] for row in rows))
        self.assertTrue(all(row["revoked_at"] is None for row in rows))
        self.assertEqual(self.client.get("/v1/auth/me", headers=self._headers(second_token)).status_code, 200)

    def test_logout_revokes_only_current_session(self):
        second_token = self._login()
        logout = self.client.post("/v1/auth/logout", headers=self._headers(self.first_token))
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(
            self.client.get("/v1/auth/me", headers=self._headers(self.first_token)).status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/v1/auth/me", headers=self._headers(second_token)).status_code,
            200,
        )

    def test_logout_all_revokes_every_session(self):
        second_token = self._login()
        logout = self.client.post("/v1/auth/logout-all", headers=self._headers(self.first_token))
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(logout.json()["revoked_sessions"], 2)
        for token in (self.first_token, second_token):
            self.assertEqual(
                self.client.get("/v1/auth/me", headers=self._headers(token)).status_code,
                401,
            )

    def test_logout_requires_authentication(self):
        self.assertEqual(self.client.post("/v1/auth/logout").status_code, 401)
        self.assertEqual(self.client.post("/v1/auth/logout-all").status_code, 401)

    def test_legacy_token_without_session_id_is_rejected(self):
        from astro_ai.auth import TokenUser, UserRole, create_access_token

        legacy = create_access_token(
            TokenUser(
                user_id="legacy-user",
                email="legacy@example.com",
                full_name="Legacy User",
                role=UserRole.SEEKER,
                preferred_timezone="UTC",
            )
        )
        self.assertEqual(
            self.client.get("/v1/auth/me", headers=self._headers(legacy)).status_code,
            401,
        )


    def test_expired_persisted_session_is_rejected(self):
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE auth_sessions SET expires_at = ? WHERE session_id = (SELECT session_id FROM auth_sessions WHERE user_id = (SELECT user_id FROM users WHERE email = ?) LIMIT 1)",
                ("2000-01-01T00:00:00+00:00", self.email),
            )
        response = self.client.get(
            "/v1/auth/me", headers=self._headers(self.first_token)
        )
        self.assertEqual(response.status_code, 401)

    def test_user_cannot_revoke_another_users_session(self):
        other = self.client.post(
            "/v1/auth/register",
            json={
                "email": "different-session-user@example.com",
                "full_name": "Different User",
                "password": "AnotherStrongPassword123!",
                "preferred_timezone": "Asia/Kolkata",
            },
        )
        self.assertEqual(other.status_code, 200)
        other_token = other.json()["access_token"]

        # Logout operates only on the authenticated user's session identifier.
        logout = self.client.post(
            "/v1/auth/logout", headers=self._headers(other_token)
        )
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(
            self.client.get(
                "/v1/auth/me", headers=self._headers(self.first_token)
            ).status_code,
            200,
        )
