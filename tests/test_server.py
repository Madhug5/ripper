import unittest

import server


class RipprAppTests(unittest.TestCase):
    def setUp(self):
        self.client = server.app.test_client()

    def test_health_endpoint_has_expected_shape(self):
        response = self.client.get("/api/health")
        try:
            self.assertEqual(response.status_code, 200)

            payload = response.get_json()
            self.assertIn("ready", payload)
            self.assertIn("checks", payload)
            self.assertIn("capabilities", payload)
            self.assertIn("errors", payload)
            self.assertIn("ffmpeg_source", payload["checks"])
        finally:
            response.close()

    def test_index_serves_html(self):
        response = self.client.get("/")
        try:
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Rippr", response.data)
        finally:
            response.close()

    def test_python_source_is_not_public(self):
        response = self.client.get("/server.py")
        try:
            self.assertEqual(response.status_code, 404)
        finally:
            response.close()


if __name__ == "__main__":
    unittest.main()
