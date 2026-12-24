import hashlib
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from astro_ai.api import create_app
from astro_ai.db import Database


class TestProxyAwareRateLimits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def _post_chart(self, client, forwarded):
        return client.post(
            "/v1/charts/generate",
            json={
                "birth_date": "1990-01-01",
                "birth_time": "12:00",
                "latitude": 19.076,
                "longitude": 72.8777,
                "timezone": "Asia/Kolkata",
            },
            headers={"X-Forwarded-For": forwarded},
        )

    def _rate_keys(self):
        with Database(self.tmp.name).connection() as conn:
            return {
                row["rate_key"]
                for row in conn.execute("SELECT rate_key FROM api_rate_limits").fetchall()
            }

    def test_untrusted_peer_cannot_spoof_forwarded_for(self):
        with patch.dict(os.environ, {"TRUSTED_PROXY_CIDRS": "10.0.0.0/8"}):
            client = TestClient(create_app(db_path=self.tmp.name), client=("198.51.100.20", 12345))
            self._post_chart(client, "203.0.113.10")
            self._post_chart(client, "203.0.113.11")
        expected = hashlib.sha256(b"chart:198.51.100.20").hexdigest()
        self.assertEqual(self._rate_keys(), {expected})

    def test_trusted_proxy_chain_resolves_first_untrusted_hop(self):
        with patch.dict(os.environ, {"TRUSTED_PROXY_CIDRS": "10.0.0.0/8"}):
            client = TestClient(create_app(db_path=self.tmp.name), client=("10.0.0.8", 12345))
            self._post_chart(client, "203.0.113.25, 10.0.0.4")
            self._post_chart(client, "203.0.113.25, 10.0.0.5")
        expected = hashlib.sha256(b"chart:203.0.113.25").hexdigest()
        self.assertEqual(self._rate_keys(), {expected})

    def test_malformed_forwarded_chain_falls_back_to_direct_peer(self):
        with patch.dict(os.environ, {"TRUSTED_PROXY_CIDRS": "10.0.0.0/8"}):
            client = TestClient(create_app(db_path=self.tmp.name), client=("10.0.0.8", 12345))
            self._post_chart(client, "not-an-ip")
        expected = hashlib.sha256(b"chart:10.0.0.8").hexdigest()
        self.assertEqual(self._rate_keys(), {expected})

    def test_invalid_proxy_configuration_fails_fast(self):
        with patch.dict(os.environ, {"TRUSTED_PROXY_CIDRS": "not-a-network"}):
            with self.assertRaises(RuntimeError):
                create_app(db_path=self.tmp.name)
