import importlib
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO


DEV_PASSWORD = "rr-test-developer"
HELPER_PASSWORD = "rr-test-helper"


class RRAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        os.environ["RR_DATABASE"] = os.path.join(cls.temp_dir.name, "test.db")
        os.environ["RR_SECRET_KEY"] = "test-secret-key-only"
        os.environ["RR_DEV_PASSWORD"] = DEV_PASSWORD
        os.environ["RR_HELPER_PASSWORD"] = HELPER_PASSWORD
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
            "/api/login", json={"username": "RR", "password": DEV_PASSWORD}
        )
        self.assertEqual(response.status_code, 200)
        token = response.get_json()["csrf_token"]
        response = admin.post(
            f"/api/admin/users/{member_id}/mute",
            headers={"X-CSRF-Token": token},
        )
        self.assertTrue(response.get_json()["enabled"])

    def test_helper_can_message_but_cannot_manage_accounts(self):
        self.register("عضو المساعد")
        member_id = self.client.get("/api/me").get_json()["user"]["id"]
        helper = self.app.test_client()
        response = helper.post(
            "/api/login",
            json={"username": "روحي RR", "password": HELPER_PASSWORD},
        )
        self.assertEqual(response.status_code, 200)
        token = response.get_json()["csrf_token"]
        response = helper.post(
            "/api/messages",
            json={"recipient_id": member_id, "body": "رسالة مساعدة"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 403)
        request_response = helper.post(
            "/api/helper/message-requests",
            json={"target_id": member_id},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(request_response.status_code, 201)
        admin = self.app.test_client()
        admin_login = admin.post(
            "/api/login", json={"username": "RR", "password": DEV_PASSWORD}
        ).get_json()
        admin_token = admin_login["csrf_token"]
        requests = admin.get("/api/admin/message-requests").get_json()["requests"]
        pending = next(item for item in requests if item["target_id"] == member_id)
        self.assertEqual(pending["target_name"], "عضو المساعد")
        admin.post(
            f"/api/admin/message-requests/{pending['id']}/approve",
            headers={"X-CSRF-Token": admin_token},
        )
        response = helper.post(
            "/api/messages",
            json={"recipient_id": member_id, "body": "رسالة مساعدة"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["message"]["sender_role"], "helper")
        response = helper.post(
            f"/api/admin/users/{member_id}/ban",
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 403)
        response = helper.post(
            "/api/posts",
            data={
                "image": (BytesIO(b"fake"), "helper.jpg", "image/jpeg"),
                "filter": "none",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 403)

    def test_helper_can_open_games_and_streaks(self):
        helper = self.app.test_client()
        login = helper.post(
            "/api/login",
            json={"username": "روحي RR", "password": HELPER_PASSWORD},
        )
        token = login.get_json()["csrf_token"]
        self.assertEqual(helper.get("/api/social/streaks").status_code, 200)
        self.assertEqual(helper.get("/api/social/rooms").status_code, 200)
        created = helper.post(
            "/api/social/rooms",
            json={"name": "لعبة روحي", "game_type": "xo", "visibility": "public"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(created.status_code, 201)

    def test_streak_starts_after_both_users_message(self):
        self.register("ستريك أول")
        first_id = self.client.get("/api/me").get_json()["user"]["id"]
        first_token = self.csrf()
        second = self.app.test_client()
        second.post(
            "/api/register",
            json={"username": "ستريك ثاني", "password": "password123"},
        )
        second_me = second.get("/api/me").get_json()
        second_id = second_me["user"]["id"]
        second_token = second_me["csrf_token"]
        self.client.post(
            "/api/messages",
            json={"recipient_id": second_id, "body": "واحد"},
            headers={"X-CSRF-Token": first_token},
        )
        response = second.post(
            "/api/messages",
            json={"recipient_id": first_id, "body": "اثنان"},
            headers={"X-CSRF-Token": second_token},
        )
        self.assertEqual(response.get_json()["message"]["streak_count"], 1)

    def test_developer_reset_and_audited_impersonation(self):
        self.register("حساب دعم")
        member_id = self.client.get("/api/me").get_json()["user"]["id"]
        admin = self.app.test_client()
        login = admin.post(
            "/api/login", json={"username": "RR", "password": DEV_PASSWORD}
        ).get_json()
        token = login["csrf_token"]
        response = admin.post(
            f"/api/admin/users/{member_id}/reset-password",
            json={"password": "new-password-123"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 200)
        response = admin.post(
            f"/api/admin/users/{member_id}/impersonate",
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(admin.get("/api/me").get_json()["user"]["impersonating"])
        support_token = response.get_json()["csrf_token"]
        response = admin.post(
            "/api/admin/stop-impersonating",
            headers={"X-CSRF-Token": support_token},
        )
        self.assertEqual(response.status_code, 200)

    def test_user_can_change_and_remove_avatar(self):
        self.register("صاحب الصورة")
        token = self.csrf()
        response = self.client.post(
            "/api/me/avatar",
            data={"avatar": (BytesIO(b"\xff\xd8\xfffake-photo"), "me.jpg", "image/jpeg")},
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200)
        avatar_url = response.get_json()["user"]["avatar_url"]
        self.assertTrue(avatar_url.startswith("/api/avatars/"))
        image = self.client.get(avatar_url)
        self.assertEqual(image.status_code, 200)
        image.close()
        removed = self.client.delete("/api/me/avatar", headers={"X-CSRF-Token": token})
        self.assertEqual(removed.status_code, 200)
        self.assertNotIn("avatar_url", removed.get_json()["user"])

    def test_photo_create_list_and_delete(self):
        self.register("مصور")
        token = self.csrf()
        response = self.client.post(
            "/api/posts",
            data={
                "caption": "صورة تجربة",
                "filter": "warm",
                "image": (BytesIO(b"fake-image-content"), "photo.jpg", "image/jpeg"),
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 201)
        post_id = response.get_json()["id"]
        posts = self.client.get("/api/posts").get_json()["posts"]
        self.assertTrue(any(post["id"] == post_id for post in posts))
        response = self.client.delete(
            f"/api/posts/{post_id}", headers={"X-CSRF-Token": token}
        )
        self.assertEqual(response.status_code, 200)

    def test_pwa_assets_exist(self):
        manifest = self.client.get("/static/manifest.webmanifest")
        worker = self.client.get("/static/service-worker.js")
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(worker.status_code, 200)
        manifest.close()
        worker.close()

    def test_call_signaling_relays_between_users(self):
        first = self.app.test_client()
        second = self.app.test_client()
        first.post(
            "/api/register",
            json={"username": "متصل أول", "password": "password123"},
        )
        second.post(
            "/api/register",
            json={"username": "متصل ثاني", "password": "password123"},
        )
        second_id = second.get("/api/me").get_json()["user"]["id"]
        socket_one = self.module.socketio.test_client(
            self.app, flask_test_client=first
        )
        socket_two = self.module.socketio.test_client(
            self.app, flask_test_client=second
        )
        socket_two.get_received()
        socket_one.emit(
            "call:offer",
            {"recipient_id": second_id, "offer": {"type": "offer", "sdp": "test"}, "video": True},
        )
        events = socket_two.get_received()
        offers = [event for event in events if event["name"] == "call:offer"]
        self.assertEqual(len(offers), 1)
        self.assertTrue(offers[0]["args"][0]["video"])
        socket_one.disconnect()
        socket_two.disconnect()

    def test_multimedia_streak_sound_and_shortcut(self):
        self.register("مرسل اجتماعي")
        first = self.client.get("/api/me").get_json()
        token = first["csrf_token"]
        second = self.app.test_client()
        second.post(
            "/api/register",
            json={"username": "مستلم اجتماعي", "password": "password123"},
        )
        second_me = second.get("/api/me").get_json()
        second_id = second_me["user"]["id"]
        response = self.client.post(
            "/api/social/streaks",
            data={
                "media": (BytesIO(b"fake-photo"), "streak.jpg", "image/jpeg"),
                "origin": "camera",
                "audience": "direct",
                "recipients": f"[{second_id}]",
                "caption": "ستريك مباشر",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 201)
        feed = second.get("/api/social/streaks").get_json()["posts"]
        self.assertEqual(feed[0]["origin"], "camera")
        response = self.client.post(
            "/api/social/sounds",
            data={
                "audio": (BytesIO(b"fake-audio"), "sound.webm", "audio/webm"),
                "name": "صوت تجربة",
                "creator_name": "RR",
                "visibility": "public",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 201)
        response = self.client.post(
            "/api/social/shortcuts",
            json={"name": "الربع", "members": [second_id]},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 201)

    def test_multi_photo_streak_and_deletes(self):
        self.register("صاحب ستريك")
        token = self.client.get("/api/me").get_json()["csrf_token"]
        other = self.app.test_client()
        other.post(
            "/api/register",
            json={"username": "مستلم صور", "password": "password123"},
        )
        other_id = other.get("/api/me").get_json()["user"]["id"]
        response = self.client.post(
            "/api/social/streaks",
            data={
                "media": [
                    (BytesIO(b"one-photo"), "one.jpg", "image/jpeg"),
                    (BytesIO(b"two-photo"), "two.jpg", "image/jpeg"),
                ],
                "origin": "gallery",
                "audience": "global",
                "recipients": "[]",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        direct = self.client.post(
            "/api/social/streaks",
            data={
                "media": (BytesIO(b"direct-photo"), "direct.jpg", "image/jpeg"),
                "origin": "camera",
                "audience": "direct",
                "recipients": f"[{other_id}]",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(direct.status_code, 201, direct.get_data(as_text=True))
        posts = other.get("/api/social/streaks").get_json()["posts"]
        grouped = [item for item in posts if len(item["slides"]) == 2]
        self.assertEqual(len(grouped), 1)
        self.assertEqual(grouped[0]["audience"], "global")
        personal = [item for item in posts if item["audience"] == "direct"]
        self.assertEqual(len(personal), 1)
        stranger = self.app.test_client()
        stranger.post(
            "/api/register",
            json={"username": "غريب ستريك", "password": "password123"},
        )
        stranger_token = stranger.get("/api/me").get_json()["csrf_token"]
        denied = stranger.delete(
            f"/api/social/streaks/{personal[0]['id']}",
            headers={"X-CSRF-Token": stranger_token},
        )
        self.assertEqual(denied.status_code, 403)
        removed = self.client.delete(
            f"/api/social/streaks/{grouped[0]['id']}",
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(removed.status_code, 200)
        self.assertFalse(any(len(item["slides"]) == 2 for item in other.get("/api/social/streaks").get_json()["posts"]))
        sound = self.client.post(
            "/api/social/sounds",
            data={
                "audio": (BytesIO(b"delete-me"), "gone.webm", "audio/webm"),
                "name": "صوت للحذف",
                "visibility": "public",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        sound_id = sound.get_json()["id"]
        blocked = stranger.delete(
            f"/api/social/sounds/{sound_id}",
            headers={"X-CSRF-Token": stranger_token},
        )
        self.assertEqual(blocked.status_code, 403)
        deleted = self.client.delete(
            f"/api/social/sounds/{sound_id}",
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(deleted.status_code, 200)
        names = [item["name"] for item in self.client.get("/api/social/sounds").get_json()["sounds"]]
        self.assertNotIn("صوت للحذف", names)

    def test_xo_uno_and_seenjeem_rooms(self):
        host = self.app.test_client()
        guest = self.app.test_client()
        host.post(
            "/api/register",
            json={"username": "مضيف ألعاب", "password": "password123"},
        )
        guest.post(
            "/api/register",
            json={"username": "ضيف ألعاب", "password": "password123"},
        )
        host_me = host.get("/api/me").get_json()
        guest_me = guest.get("/api/me").get_json()
        host_token = host_me["csrf_token"]
        guest_token = guest_me["csrf_token"]

        xo = host.post(
            "/api/social/rooms",
            json={"name": "إكس أو", "game_type": "xo", "visibility": "public"},
            headers={"X-CSRF-Token": host_token},
        ).get_json()
        guest.post(
            f"/api/social/rooms/{xo['id']}/join",
            json={},
            headers={"X-CSRF-Token": guest_token},
        )
        response = host.post(
            f"/api/social/rooms/{xo['id']}/start",
            headers={"X-CSRF-Token": host_token},
        )
        self.assertEqual(response.status_code, 200)
        response = host.post(
            f"/api/social/rooms/{xo['id']}/xo/move",
            json={"position": 0},
            headers={"X-CSRF-Token": host_token},
        )
        self.assertEqual(response.status_code, 200)

        uno = host.post(
            "/api/social/rooms",
            json={"name": "أونو", "game_type": "uno", "visibility": "public"},
            headers={"X-CSRF-Token": host_token},
        ).get_json()
        guest.post(
            f"/api/social/rooms/{uno['id']}/join",
            json={},
            headers={"X-CSRF-Token": guest_token},
        )
        host.post(
            f"/api/social/rooms/{uno['id']}/start",
            headers={"X-CSRF-Token": host_token},
        )
        uno_room = host.get(f"/api/social/rooms/{uno['id']}").get_json()["room"]
        self.assertEqual(uno_room["state"]["phase"], "playing")
        self.assertEqual(len(uno_room["state"]["your_hand"]), 7)
        self.assertIsNone(uno_room["closes_at"])
        guest.post(
            f"/api/social/rooms/{uno['id']}/leave",
            headers={"X-CSRF-Token": guest_token},
        )
        waiting = host.get(f"/api/social/rooms/{uno['id']}").get_json()["room"]
        self.assertEqual(waiting["player_count"], 1)
        self.assertTrue(waiting["closes_at"])

        quiz = host.post(
            "/api/social/rooms",
            json={"name": "سين جيم", "game_type": "seenjeem", "visibility": "public"},
            headers={"X-CSRF-Token": host_token},
        ).get_json()
        response = host.post(
            f"/api/social/rooms/{quiz['id']}/seenjeem/setup",
            json={
                "teams": ["الأول", "الثاني"],
                "categories": ["عامة", "سيارات", "تاريخ", "جغرافيا", "علوم", "رياضة"],
            },
            headers={"X-CSRF-Token": host_token},
        )
        self.assertEqual(response.status_code, 200)
        catalog = host.get("/api/social/seenjeem/categories").get_json()["categories"]
        self.assertGreater(len(catalog), 6)
        self.assertTrue(all(item.get("image") for item in catalog))
        self.assertEqual(
            [question["points"] for question in catalog[0]["questions"]],
            [100, 100, 200, 200, 400, 400, 600, 600],
        )
        response = host.post(
            f"/api/social/rooms/{quiz['id']}/seenjeem/select",
            json={"category": "سيارات", "points": 100, "slot": 1},
            headers={"X-CSRF-Token": host_token},
        )
        self.assertEqual(response.status_code, 200)
        response = host.post(
            f"/api/social/rooms/{quiz['id']}/seenjeem/setup",
            json={"teams": ["كل الفئات", "الثانية"], "categories": [item["name"] for item in catalog]},
            headers={"X-CSRF-Token": host_token},
        )
        self.assertEqual(response.status_code, 200)

    def test_seen_questions_never_repeat_and_reveal_reaches_both(self):
        host = self.app.test_client()
        guest = self.app.test_client()
        host.post("/api/register", json={"username": "مقدم سين", "password": "password123"})
        guest.post("/api/register", json={"username": "فريق سين", "password": "password123"})
        host_token = host.get("/api/me").get_json()["csrf_token"]
        guest_token = guest.get("/api/me").get_json()["csrf_token"]
        first = host.post(
            "/api/social/rooms",
            json={"name": "جولة أولى", "game_type": "seenjeem", "visibility": "public"},
            headers={"X-CSRF-Token": host_token},
        ).get_json()
        guest.post(
            f"/api/social/rooms/{first['id']}/join",
            json={},
            headers={"X-CSRF-Token": guest_token},
        )
        host.post(
            f"/api/social/rooms/{first['id']}/seenjeem/setup",
            json={"teams": ["أ", "ب"], "categories": ["لغات"]},
            headers={"X-CSRF-Token": host_token},
        )
        host.post(
            f"/api/social/rooms/{first['id']}/seenjeem/select",
            json={"category": "لغات", "points": 100, "slot": 0},
            headers={"X-CSRF-Token": host_token},
        )
        hidden = guest.get(f"/api/social/rooms/{first['id']}").get_json()["room"]["state"]["active_question"]
        self.assertNotIn("answer", hidden)
        question = host.get(f"/api/social/rooms/{first['id']}").get_json()["room"]["state"]["active_question"]
        host.post(
            f"/api/social/rooms/{first['id']}/seenjeem/reveal",
            headers={"X-CSRF-Token": host_token},
        )
        shown = guest.get(f"/api/social/rooms/{first['id']}").get_json()["room"]["state"]["active_question"]
        self.assertEqual(shown["answer"], question["answer"])
        self.assertTrue(shown["revealed"])
        second = host.post(
            "/api/social/rooms",
            json={"name": "جولة ثانية", "game_type": "seenjeem", "visibility": "public"},
            headers={"X-CSRF-Token": host_token},
        ).get_json()
        host.post(
            f"/api/social/rooms/{second['id']}/seenjeem/setup",
            json={"teams": ["أ", "ب"], "categories": ["لغات"]},
            headers={"X-CSRF-Token": host_token},
        )
        host.post(
            f"/api/social/rooms/{second['id']}/seenjeem/select",
            json={"category": "لغات", "points": 100, "slot": 0},
            headers={"X-CSRF-Token": host_token},
        )
        again = host.get(f"/api/social/rooms/{second['id']}").get_json()["room"]["state"]["active_question"]
        self.assertNotEqual(again["question"], question["question"])
        catalog = host.get("/api/social/seenjeem/categories").get_json()["categories"]
        self.assertIn("لغات", [item["name"] for item in catalog])
        self.assertGreater(len(catalog), 12)
        films = next(item for item in catalog if item["name"] == "أفلام")
        self.assertEqual([topic["name"] for topic in films["topics"]], ["رسوم", "سينما"])
        host.post(
            f"/api/social/rooms/{second['id']}/seenjeem/resolve",
            json={"team": None},
            headers={"X-CSRF-Token": host_token},
        )
        picked = host.post(
            f"/api/social/rooms/{second['id']}/seenjeem/select",
            json={"category": "لغات", "topic": "عالمية", "points": 200, "slot": 0},
            headers={"X-CSRF-Token": host_token},
        )
        self.assertEqual(picked.status_code, 200, picked.get_data(as_text=True))
        self.assertEqual(
            host.get(f"/api/social/rooms/{second['id']}").get_json()["room"]["state"]["active_question"]["topic"],
            "عالمية",
        )

    def test_lonely_game_closes_after_the_deadline(self):
        host = self.app.test_client()
        host.post("/api/register", json={"username": "غرفة فاضية", "password": "password123"})
        token = host.get("/api/me").get_json()["csrf_token"]
        created = host.post(
            "/api/social/rooms",
            json={"name": "بدون لاعبين", "game_type": "uno", "visibility": "public"},
            headers={"X-CSRF-Token": token},
        ).get_json()
        room = host.get(f"/api/social/rooms/{created['id']}").get_json()["room"]
        self.assertEqual(room["player_count"], 1)
        self.assertTrue(room["closes_at"])
        past = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(timespec="seconds")
        database = sqlite3.connect(os.environ["RR_DATABASE"])
        database.execute(
            "UPDATE social_game_rooms SET closes_at = ? WHERE id = ?",
            (past, created["id"]),
        )
        database.commit()
        database.close()
        rooms = host.get("/api/social/rooms").get_json()["rooms"]
        self.assertFalse(any(item["id"] == created["id"] for item in rooms))
        self.assertEqual(host.get(f"/api/social/rooms/{created['id']}").status_code, 404)

    def test_streak_views_save_expiry_and_reply(self):
        self.register("راسل ستريك")
        token = self.csrf()
        me = self.client.get("/api/me").get_json()["user"]
        viewer = self.app.test_client()
        viewer.post("/api/register", json={"username": "شاف الستريك", "password": "password123"})
        viewer_id = viewer.get("/api/me").get_json()["user"]["id"]
        viewer_token = viewer.get("/api/me").get_json()["csrf_token"]
        created = self.client.post(
            "/api/social/streaks",
            data={
                "media": (BytesIO(b"saved-photo"), "keep.jpg", "image/jpeg"),
                "origin": "camera",
                "audience": "direct",
                "recipients": f"[{viewer_id}]",
                "caption": "صورة خاصة",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        post_id = created.get_json()["id"]
        stranger = self.app.test_client()
        stranger.post("/api/register", json={"username": "ما يشوف", "password": "password123"})
        stranger_token = stranger.get("/api/me").get_json()["csrf_token"]
        denied = stranger.post(
            f"/api/social/streaks/{post_id}/view",
            headers={"X-CSRF-Token": stranger_token},
        )
        self.assertEqual(denied.status_code, 404)
        seen = viewer.post(
            f"/api/social/streaks/{post_id}/view",
            headers={"X-CSRF-Token": viewer_token},
        )
        self.assertEqual(seen.status_code, 200)
        mine = self.client.get("/api/social/streaks").get_json()["posts"]
        posted = next(item for item in mine if item["id"] == post_id)
        self.assertEqual(posted["viewers"][0]["username"], "شاف الستريك")
        self.assertFalse(posted["viewers"][0]["saved"])
        saved = viewer.post(
            f"/api/social/streaks/{post_id}/save",
            headers={"X-CSRF-Token": viewer_token},
        )
        self.assertEqual(saved.status_code, 200, saved.get_data(as_text=True))
        self.assertTrue(saved.get_json()["saved"])
        self.assertFalse(any(
            item["id"] == post_id for item in viewer.get("/api/social/streaks").get_json()["posts"]
        ))
        chat = viewer.get(f"/api/messages/{me['id']}").get_json()["messages"]
        photo = next(item for item in chat if item.get("image_url"))
        self.assertEqual(photo["body"], "صورة خاصة")
        self.assertEqual(photo["sender_id"], me["id"])
        image = viewer.get(photo["image_url"])
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.data, b"saved-photo")
        again = viewer.post(
            f"/api/social/streaks/{post_id}/save",
            headers={"X-CSRF-Token": viewer_token},
        )
        self.assertFalse(again.get_json()["saved"])
        past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="seconds")
        database = sqlite3.connect(os.environ["RR_DATABASE"])
        database.execute(
            "UPDATE social_streak_views SET seen_at = ? WHERE viewer_id = ?",
            (past, viewer_id),
        )
        database.commit()
        database.close()
        gone = viewer.get("/api/social/streaks").get_json()["posts"]
        self.assertFalse(any(item["id"] == post_id for item in gone))
        still = self.client.get("/api/social/streaks").get_json()["posts"]
        kept = next(item for item in still if item["id"] == post_id)
        self.assertTrue(kept["viewers"][0]["saved"])
        first = viewer.post(
            "/api/messages",
            json={"recipient_id": me["id"], "body": "وصلت"},
            headers={"X-CSRF-Token": viewer_token},
        ).get_json()["message"]
        reply = self.client.post(
            "/api/messages",
            json={"recipient_id": viewer_id, "body": "رديت", "reply_to": first["id"]},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(reply.status_code, 201, reply.get_data(as_text=True))
        self.assertEqual(reply.get_json()["message"]["reply_body"], "وصلت")
        bad = self.client.post(
            "/api/messages",
            json={"recipient_id": viewer_id, "body": "رد غلط", "reply_to": 999999},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(bad.status_code, 400)

    def test_helper_account_and_streaks_are_private_to_the_developer(self):
        person = self.app.test_client()
        person.post("/api/register", json={"username": "يشوف الناس", "password": "password123"})
        visible = [user["username"] for user in person.get("/api/users").get_json()["users"]]
        self.assertNotIn("روحي RR", visible)
        helper = self.app.test_client()
        helper.post("/api/login", json={"username": "روحي RR", "password": HELPER_PASSWORD})
        helper_token = helper.get("/api/me").get_json()["csrf_token"]
        created = helper.post(
            "/api/social/streaks",
            data={
                "media": (BytesIO(b"helper-story"), "helper.jpg", "image/jpeg"),
                "origin": "gallery",
                "audience": "global",
                "recipients": "[]",
            },
            headers={"X-CSRF-Token": helper_token},
            content_type="multipart/form-data",
        )
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        post_id = created.get_json()["id"]
        self.assertFalse(any(item["id"] == post_id for item in person.get("/api/social/streaks").get_json()["posts"]))
        self.assertEqual(person.post(
            f"/api/social/streaks/{post_id}/view",
            headers={"X-CSRF-Token": person.get("/api/me").get_json()["csrf_token"]},
        ).status_code, 404)
        developer = self.app.test_client()
        developer.post("/api/login", json={"username": "RR", "password": DEV_PASSWORD})
        dev_names = [user["username"] for user in developer.get("/api/users").get_json()["users"]]
        self.assertIn("روحي RR", dev_names)
        self.assertTrue(any(
            item["id"] == post_id for item in developer.get("/api/social/streaks").get_json()["posts"]
        ))

    def test_saved_private_and_public_sounds(self):
        self.register("صاحب صوت")
        token = self.csrf()
        listener = self.app.test_client()
        listener.post("/api/register", json={"username": "سامع", "password": "password123"})
        listener_token = listener.get("/api/me").get_json()["csrf_token"]
        public = self.client.post(
            "/api/social/sounds",
            data={
                "audio": (BytesIO(b"public-audio"), "public.webm", "audio/webm"),
                "name": "صوت عام للتجربة",
                "visibility": "public",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(public.status_code, 201, public.get_data(as_text=True))
        public_id = public.get_json()["id"]
        private = self.client.post(
            "/api/social/sounds",
            data={
                "audio": (BytesIO(b"private-audio"), "private.webm", "audio/webm"),
                "name": "صوت خاص للتجربة",
                "visibility": "private",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(private.status_code, 201)
        private_id = private.get_json()["id"]
        heard = listener.get("/api/social/sounds").get_json()["sounds"]
        heard_ids = {item["id"] for item in heard}
        self.assertIn(public_id, heard_ids)
        self.assertNotIn(private_id, heard_ids)
        blocked = listener.post(
            f"/api/social/sounds/{private_id}/save",
            headers={"X-CSRF-Token": listener_token},
        )
        self.assertEqual(blocked.status_code, 404)
        saved = listener.post(
            f"/api/social/sounds/{public_id}/save",
            headers={"X-CSRF-Token": listener_token},
        )
        self.assertTrue(saved.get_json()["saved"])
        library = listener.get("/api/social/sounds").get_json()["sounds"]
        marked = next(item for item in library if item["id"] == public_id)
        self.assertTrue(marked["saved"])
        removed = listener.post(
            f"/api/social/sounds/{public_id}/save",
            headers={"X-CSRF-Token": listener_token},
        )
        self.assertFalse(removed.get_json()["saved"])

    def test_phone_audio_video_volume_and_saved_story_sound(self):
        self.register("يرفع صوت")
        token = self.csrf()
        listener = self.app.test_client()
        listener.post("/api/register", json={"username": "يحفظ ستريك", "password": "password123"})
        listener_id = listener.get("/api/me").get_json()["user"]["id"]
        listener_token = listener.get("/api/me").get_json()["csrf_token"]
        screen = self.client.post(
            "/api/social/sounds",
            data={
                "audio": (BytesIO(b"screen-recording"), "ScreenRecording.mp4", "video/mp4"),
                "name": "تسجيل شاشة",
                "visibility": "private",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(screen.status_code, 201, screen.get_data(as_text=True))
        for name, mime, filename in (
            ("صوت كودك", "audio/webm;codecs=opus", "clip.webm"),
            ("صوت جوال", "application/octet-stream", "voice.m4a"),
            ("صوت AAC", "audio/aac", "note.aac"),
        ):
            created = self.client.post(
                "/api/social/sounds",
                data={
                    "audio": (BytesIO(b"phone-audio"), filename, mime),
                    "name": name,
                    "visibility": "private",
                },
                headers={"X-CSRF-Token": token},
                content_type="multipart/form-data",
            )
            self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        sound_id = created.get_json()["id"]
        streak = self.client.post(
            "/api/social/streaks",
            data={
                "media": [
                    (BytesIO(b"frame-one"), "one.jpg", "image/jpeg"),
                    (BytesIO(b"frame-video"), "clip.mp4", "video/mp4"),
                ],
                "origin": "gallery",
                "audience": "direct",
                "recipients": f"[{listener_id}]",
                "sound_id": str(sound_id),
                "sound_x": "20",
                "sound_y": "70",
                "video_volume": "0.25",
            },
            headers={"X-CSRF-Token": token},
            content_type="multipart/form-data",
        )
        self.assertEqual(streak.status_code, 201, streak.get_data(as_text=True))
        post_id = streak.get_json()["id"]
        posts = listener.get("/api/social/streaks").get_json()["posts"]
        story = next(item for item in posts if any(slide["id"] == post_id for slide in item["slides"]))
        video = next(slide for slide in story["slides"] if slide["media_type"] == "video")
        self.assertEqual(video["video_volume"], 0.25)
        self.assertEqual(story["sound_name"], "صوت AAC")
        played = listener.get(story["sound_url"])
        self.assertEqual(played.status_code, 200)
        stranger = self.app.test_client()
        stranger.post("/api/register", json={"username": "ما يسمع", "password": "password123"})
        self.assertEqual(stranger.get(story["sound_url"]).status_code, 403)
        saved = listener.post(
            f"/api/social/streaks/{post_id}/save",
            headers={"X-CSRF-Token": listener_token},
        )
        self.assertTrue(saved.get_json()["saved"])
        chat = listener.get(f"/api/messages/{self.client.get('/api/me').get_json()['user']['id']}").get_json()["messages"]
        photos = [item for item in chat if item.get("image_url")]
        self.assertEqual(len(photos), 2)
        self.assertTrue(all(item["sound_url"] == story["sound_url"] for item in photos))
        self.assertTrue(all(item["sound_name"] == "صوت AAC" for item in photos))
        video_message = next(item for item in photos if item["image_url"].endswith(".mp4"))
        self.assertEqual(video_message["video_volume"], 0.25)
        self.assertEqual(listener.get(photos[0]["image_url"]).status_code, 200)


if __name__ == "__main__":
    unittest.main()
