import importlib
import os
import tempfile
import unittest


class RRAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        os.environ["RR_DATABASE"] = os.path.join(cls.temp_dir.name, "test.db")
        os.environ["RR_SECRET_KEY"] = "test-secret-key-only"
        cls.module = importlib.import_module("app")
        cls.app = cls.module.app
        cls.app.config.update(TESTING=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp_dir.cleanup()

    def setUp(self):
        self.client = self.app.test_client()

    def register(self, username, password="password123"):
        return self.client.post(
            "/api/register", json={"username": username, "password": password}
        )

    def csrf(self):
        return self.client.get("/api/me").get_json()["csrf_token"]

    def test_password_must_be_eight_characters(self):
        response = self.register("قصير", "1234567")
        self.assertEqual(response.status_code, 400)

    def test_register_and_login(self):
        response = self.register("مستخدم")
        self.assertEqual(response.status_code, 201)
        self.client.post("/api/logout", headers={"X-CSRF-Token": self.csrf()})
        response = self.client.post(
            "/api/login", json={"username": "مستخدم", "password": "password123"}
        )
        self.assertEqual(response.status_code, 200)

    def test_message_and_block_flow(self):
        self.register("الأول")
        first_csrf = self.csrf()
        with self.app.test_client() as second:
            response = second.post(
                "/api/register",
                json={"username": "الثاني", "password": "password123"},
            )
            self.assertEqual(response.status_code, 201)
            second_id = second.get("/api/me").get_json()["user"]["id"]

        response = self.client.post(
            "/api/messages",
            json={"recipient_id": second_id, "body": "أهلًا"},
            headers={"X-CSRF-Token": first_csrf},
        )
        self.assertEqual(response.status_code, 201)
        response = self.client.post(
            f"/api/users/{second_id}/block",
            headers={"X-CSRF-Token": first_csrf},
        )
        self.assertTrue(response.get_json()["blocked"])
        response = self.client.post(
            "/api/messages",
            json={"recipient_id": second_id, "body": "لن تصل"},
            headers={"X-CSRF-Token": first_csrf},
        )
        self.assertEqual(response.status_code, 403)

    def test_developer_account_and_admin_controls(self):
        self.register("عضو")
        member_id = self.client.get("/api/me").get_json()["user"]["id"]
        admin = self.app.test_client()
        response = admin.post(
            "/api/login", json={"username": "RR", "password": "i love you R"}
        )
        self.assertEqual(response.status_code, 200)
        token = response.get_json()["csrf_token"]
        response = admin.post(
            f"/api/admin/users/{member_id}/mute",
            headers={"X-CSRF-Token": token},
        )
        self.assertTrue(response.get_json()["enabled"])


if __name__ == "__main__":
    unittest.main()
