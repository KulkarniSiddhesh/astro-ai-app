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


if __name__ == "__main__":
    unittest.main()
