import json
import os
import tempfile
import unittest
from fastapi.testclient import TestClient

from astro_ai.api import create_app


class TestPWAAssetRoutes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.client = TestClient(create_app(db_path=self._tmp.name))

    def tearDown(self):
        if os.path.exists(self._tmp.name):
            os.remove(self._tmp.name)

    def test_manifest_service_worker_and_icon_are_served(self):
        manifest = self.client.get("/manifest.webmanifest")
        worker = self.client.get("/sw.js")
        icon = self.client.get("/icon.svg")
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(worker.status_code, 200)
        self.assertEqual(icon.status_code, 200)
        self.assertEqual(manifest.json()["display"], "standalone")
        self.assertIn("Service-Worker-Allowed", worker.headers)
        self.assertIn("Never cache authenticated", worker.text)
        self.assertIn("<svg", icon.text)
