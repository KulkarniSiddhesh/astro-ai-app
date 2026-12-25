import unittest
from pydantic import ValidationError

from astro_ai.auth import LoginRequest, RegisterRequest


class TestAuthenticationInputBounds(unittest.TestCase):
    def test_registration_rejects_oversized_email(self):
        with self.assertRaises(ValidationError):
            RegisterRequest(
                email=("a" * 321) + "@example.com",
                full_name="Test User",
                password="StrongPassword123!",
                preferred_timezone="Asia/Kolkata",
            )

    def test_registration_rejects_oversized_password_before_hashing(self):
        with self.assertRaises(ValidationError):
            RegisterRequest(
                email="test@example.com",
                full_name="Test User",
                password="x" * 257,
                preferred_timezone="Asia/Kolkata",
            )

    def test_registration_rejects_oversized_profile_fields(self):
        with self.assertRaises(ValidationError):
            RegisterRequest(
                email="test@example.com",
                full_name="x" * 121,
                password="StrongPassword123!",
                preferred_timezone="Asia/Kolkata",
            )

    def test_login_rejects_oversized_password_before_hash_verification(self):
        with self.assertRaises(ValidationError):
            LoginRequest(email="test@example.com", password="x" * 257)

    def test_login_accepts_existing_normal_credentials(self):
        request = LoginRequest(email="test@example.com", password="StrongPassword123!")
        self.assertEqual(request.email, "test@example.com")
