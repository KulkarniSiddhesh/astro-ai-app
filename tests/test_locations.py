import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from astro_ai.api import create_app


class _PhotonResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "name": "Pune",
                        "city": "Pune",
                        "state": "Maharashtra",
                        "country": "India",
                        "countrycode": "IN",
                        "type": "city",
                    },
                    "geometry": {"type": "Point", "coordinates": [73.8567, 18.5204]},
                }
            ]
        }


class TestGlobalLocationSearch(unittest.TestCase):
    def test_returns_city_coordinates_and_iana_timezone(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(db_path=str(Path(directory) / "locations.db"))
            client = TestClient(app)
            with patch("astro_ai.api.httpx.get", return_value=_PhotonResponse()) as geocode, patch(
                "astro_ai.api.TimezoneFinder.timezone_at", return_value="Asia/Kolkata"
            ):
                response = client.get("/v1/locations/search", params={"q": "Pune"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()[0]["city"], "Pune")
                self.assertEqual(response.json()[0]["country"], "India")
                self.assertEqual(response.json()[0]["timezone"], "Asia/Kolkata")
                self.assertAlmostEqual(response.json()[0]["latitude"], 18.5204)
                client.get("/v1/locations/search", params={"q": "pune"})
                self.assertEqual(geocode.call_count, 1)

    def test_rejects_too_short_queries(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(db_path=str(Path(directory) / "locations.db"))
            response = TestClient(app).get("/v1/locations/search", params={"q": "x"})
            self.assertEqual(response.status_code, 422)

    def test_upstream_failure_is_a_controlled_service_error(self):
        import httpx

        with tempfile.TemporaryDirectory() as directory:
            app = create_app(db_path=str(Path(directory) / "locations.db"))
            client = TestClient(app)
            with patch("astro_ai.api.httpx.get", side_effect=httpx.ConnectError("offline")):
                response = client.get("/v1/locations/search", params={"q": "Pune"})
            self.assertEqual(response.status_code, 503)
            self.assertIn("temporarily unavailable", response.json()["detail"])

    def test_marketplace_is_disabled_by_default_in_production(self):
        import os

        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ,
            {
                "ENV": "production",
                "PII_MASTER_KEY_B64": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            },
            clear=True,
        ):
            app = create_app(db_path=str(Path(directory) / "production.db"))
            response = TestClient(app).get("/v1/config/features")
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["marketplace_booking_enabled"])

    def test_fx_reference_rates_are_dynamic_and_currency_minor_units_are_correct(self):
        from astro_ai import payments

        class _RatesResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {"base": "USD", "date": "2026-12-22", "rates": {"INR": 92.8, "JPY": 161.68, "KWD": 0.307}}

        with patch.object(payments, "FX_RATES_FROM_USD", {"USD": 1.0}), patch.object(
            payments, "_FX_RATES_UPDATED_AT", 0.0
        ), patch("astro_ai.payments.httpx.get", return_value=_RatesResponse()):
            rates = payments.get_fx_rates()
            self.assertEqual(rates["JPY"], 161.68)
            self.assertEqual(payments.convert_usd_to_minor(1.0, "JPY"), 162)
            self.assertEqual(payments.convert_usd_to_minor(1.0, "KWD"), 307)
            with self.assertRaises(ValueError):
                payments.select_provider("JPY")

    def test_timezone_resolution_covers_multiple_regions(self):
        from timezonefinder import TimezoneFinder

        finder = TimezoneFinder()
        samples = [
            (18.5204, 73.8567, "Asia/Kolkata"),
            (51.5074, -0.1278, "Europe/London"),
            (40.7128, -74.0060, "America/New_York"),
            (-33.8688, 151.2093, "Australia/Sydney"),
        ]
        for latitude, longitude, expected in samples:
            with self.subTest(expected=expected):
                self.assertEqual(finder.timezone_at(lat=latitude, lng=longitude), expected)

    def test_registration_rejects_unknown_timezone(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(db_path=str(Path(directory) / "invalid-timezone.db"))
            response = TestClient(app).post(
                "/v1/auth/register",
                json={
                    "email": "invalid-zone@example.com",
                    "full_name": "Invalid Zone",
                    "password": "StrongPassword123!",
                    "preferred_timezone": "Mars/Olympus",
                },
            )
            self.assertEqual(response.status_code, 422)


class TestWebAssetReadiness(unittest.TestCase):
    def test_missing_frontend_assets_never_return_a_success_placeholder(self):
        import os

        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ,
            {
                "ASTROAI_WEB_DIR": directory,
                "PII_MASTER_KEY_B64": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            },
            clear=False,
        ):
            app = create_app(db_path=str(Path(directory) / "assets.db"))
            response = TestClient(app).get("/")
            self.assertEqual(response.status_code, 503)
            self.assertIn("web application assets are missing", response.json()["detail"].lower())
            health = response = TestClient(app).get("/healthz")
            self.assertEqual(health.status_code, 503)
            self.assertIn("assets are missing", health.json()["detail"].lower())


if __name__ == "__main__":
    unittest.main()
