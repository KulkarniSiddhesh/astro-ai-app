import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from astro_ai.api import create_app


class TestRequestObservability(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.client = TestClient(create_app(db_path=self._tmp.name))

    def tearDown(self):
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def test_request_id_security_headers_and_private_api_cache_policy(self):
        response = self.client.get("/healthz", headers={"X-Request-ID": "safe-test-request-123"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Request-ID"], "safe-test-request-123")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["Referrer-Policy"], "strict-origin-when-cross-origin")

        private_response = self.client.get("/v1/config/currencies")
        self.assertEqual(private_response.headers["Cache-Control"], "no-store")
