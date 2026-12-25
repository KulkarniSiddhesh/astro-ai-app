import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from astro_ai.api import create_app


class TestPublicComputeAbuseControls(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.env = patch.dict(
            os.environ,
            {"PUBLIC_COMPUTE_LIMIT": "2", "PUBLIC_COMPUTE_WINDOW_SECONDS": "60"},
        )
        self.env.start()
        self.client = TestClient(create_app(db_path=self.tmp.name), client=("198.51.100.40", 12345))

    def tearDown(self):
        self.env.stop()
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def test_bayesian_calibration_is_rate_limited_per_client(self):
        payload = {"category": "career", "hits": 8, "misses": 2}
        self.assertEqual(self.client.post("/v1/novel/bayesian-calibration", json=payload).status_code, 200)
        self.assertEqual(self.client.post("/v1/novel/bayesian-calibration", json=payload).status_code, 200)
        limited = self.client.post("/v1/novel/bayesian-calibration", json=payload)
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited.headers)

    def test_calibration_rejects_unbounded_or_invalid_inputs(self):
        invalid_payloads = [
            {"category": "career", "hits": -1, "misses": 2},
            {"category": "career", "hits": 100001, "misses": 2},
            {"category": "career", "hits": 1, "misses": 2, "prior_alpha": 0},
            {"category": "x" * 65, "hits": 1, "misses": 2},
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                response = self.client.post("/v1/novel/bayesian-calibration", json=payload)
                self.assertEqual(response.status_code, 422)

    def test_compute_rate_limit_is_scoped_to_endpoint(self):
        payload = {"category": "career", "hits": 8, "misses": 2}
        for _ in range(2):
            self.client.post("/v1/novel/bayesian-calibration", json=payload)
        limited = self.client.post("/v1/novel/bayesian-calibration", json=payload)
        self.assertEqual(limited.status_code, 429)
        # The same client can still use a different public compute endpoint.
        nearby = self.client.post(
            "/v1/guruji/nearby",
            json={"latitude": 19.076, "longitude": 72.8777, "puja_id": "not-a-real-puja"},
        )
        self.assertNotEqual(nearby.status_code, 429)

