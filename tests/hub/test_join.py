"""Join page: served, info shape, token only for the host machine."""
import unittest

from hub_helpers import TOKEN, build  # noqa: F401  (sets sys.path)
from fastapi.testclient import TestClient

from app.join_routes import TOKEN_PLACEHOLDER, is_local, join_info


class JoinTest(unittest.TestCase):
    def setUp(self):
        self.app = build()[0]

    def test_page_served(self):
        r = TestClient(self.app).get("/join")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Join this project", r.text)

    def test_info_shape_local(self):
        c = TestClient(self.app, client=("127.0.0.1", 5000))
        info = c.get("/api/join/info", headers={"host": "192.168.1.20:8000"}).json()
        self.assertEqual(info["server"], "http://192.168.1.20:8000")
        self.assertTrue(info["local"])
        self.assertEqual(info["token"], TOKEN)
        ids = [p["id"] for p in info["people"]]
        self.assertEqual(ids, ["maya", "jonas", "lena", "sara", "clara"])
        jonas = info["people"][1]
        self.assertEqual(jonas["url"], "http://192.168.1.20:8000/project?as=jonas")
        self.assertIn(f"--token {TOKEN}", jonas["bridge_command"])
        self.assertIn("--agent claude-code", jonas["bridge_command"])
        self.assertNotIn("bridge_command", info["people"][0])

    def test_token_hidden_for_other_laptop(self):
        c = TestClient(self.app, client=("10.0.0.9", 5000))
        r = c.get("/api/join/info", headers={"host": "192.168.1.20:8000"})
        info = r.json()
        self.assertFalse(info["local"])
        self.assertIsNone(info["token"])
        self.assertNotIn(TOKEN, r.text)
        self.assertIn(TOKEN_PLACEHOLDER, info["people"][2]["bridge_command"])

    def test_helpers(self):
        self.assertTrue(is_local("127.0.0.1", "192.168.1.20"))
        self.assertTrue(is_local("192.168.1.20", "192.168.1.20"))
        self.assertFalse(is_local("192.168.1.21", "192.168.1.20"))
        self.assertFalse(is_local("", None))
        self.assertIsNone(join_info("http://x:8000", "t", False)["token"])


if __name__ == "__main__":
    unittest.main()
