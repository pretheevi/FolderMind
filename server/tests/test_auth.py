from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import main
from db.database import get_db
from routes import auth
from routes.access import current_user
from tests.support import DatabaseTest, patch

PASSWORD = "correct horse"  # a made-up one


class Auth(DatabaseTest):
    def setUp(self):
        super().setUp()
        main.app.dependency_overrides.pop(current_user, None)  # the real check
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        auth._failed.clear()

    def client(self):
        return TestClient(main.app)

    def admin(self):
        client = self.client()
        reply = client.post("/api/auth/setup", json={"username": "Boss", "password": PASSWORD})
        self.assertEqual(reply.status_code, 201, reply.text)
        return client

    def member(self, admin, name="worker", role="member"):
        """A user who has chosen their own password, and their id."""
        made = admin.post("/api/auth/users", json={"username": name, "password": PASSWORD, "role": role})
        self.assertEqual(made.status_code, 201, made.text)
        client = self.client()
        client.post("/api/auth/login", json={"username": name, "password": PASSWORD})
        changed = client.post("/api/auth/password", json={"current": PASSWORD, "password": "my own words"})
        self.assertEqual(changed.status_code, 200, changed.text)
        return client, made.json()["id"]

    def test_every_endpoint_needs_a_login(self):
        public = {("GET", "/api/auth/status"), ("POST", "/api/auth/setup"), ("POST", "/api/auth/login"),
                  ("POST", "/api/auth/logout")}
        checked = 0
        for path, methods in main.app.openapi()["paths"].items():
            for method in (m.upper() for m in methods):
                if (method, path) in public:
                    continue
                url = path
                while "{" in url:
                    start, end = url.index("{"), url.index("}")
                    url = url[:start] + "00000000-0000-0000-0000-000000000000" + url[end + 1:]
                reply = self.client().request(method, url)
                self.assertEqual(reply.status_code, 401, f"{method} {path}: {reply.text}")
                checked += 1
        self.assertGreater(checked, 40)

    def test_the_first_account_is_an_admin_and_there_is_only_one_setup(self):
        self.assertEqual(self.client().get("/api/auth/status").json(), {"setup": True, "user": None, "needs_key": False})
        admin = self.admin()
        status = admin.get("/api/auth/status").json()
        self.assertEqual((status["setup"], status["user"]["username"], status["user"]["role"]), (False, "boss", "admin"))
        again = self.client().post("/api/auth/setup", json={"username": "other", "password": PASSWORD})
        self.assertEqual(again.status_code, 409)
        self.assertEqual(admin.get("/api/items").status_code, 200)
        saved = self.cur.execute("SELECT password_hash FROM users;").fetchone()["password_hash"]
        self.assertNotIn(PASSWORD, saved)

    def test_logging_out_and_wrong_passwords(self):
        admin = self.admin()
        cookie = admin.cookies.get("foldermind_session")
        self.assertEqual(admin.post("/api/auth/logout").status_code, 204)
        admin.cookies.set("foldermind_session", cookie)  # the old one no longer works
        self.assertEqual(admin.get("/api/items").status_code, 401)
        for _ in range(auth.TRIES):
            wrong = self.client().post("/api/auth/login", json={"username": "boss", "password": "no"})
            self.assertEqual(wrong.status_code, 401)
        blocked = self.client().post("/api/auth/login", json={"username": "boss", "password": PASSWORD})
        self.assertEqual(blocked.status_code, 429)

    def test_a_new_user_must_choose_a_password(self):
        admin = self.admin()
        admin.post("/api/auth/users", json={"username": "new", "password": PASSWORD})
        client = self.client()
        client.post("/api/auth/login", json={"username": "new", "password": PASSWORD})
        self.assertEqual(client.get("/api/items").status_code, 403)
        client.post("/api/auth/password", json={"current": PASSWORD, "password": "my own words"})
        self.assertEqual(client.get("/api/items").status_code, 200)

    def test_only_an_admin_manages_users_and_projects(self):
        admin = self.admin()
        editor, _ = self.member(admin, role="editor")
        self.assertEqual(editor.get("/api/auth/users").status_code, 403)
        with patch("settings.LOCAL_PROJECTS", True):
            self.assertEqual(editor.post("/api/projects", json={"path": "C:/x"}).status_code, 403)
        me = admin.get("/api/auth/status").json()["user"]["id"]
        self.assertEqual(admin.patch(f"/api/auth/users/{me}", json={"role": "member"}).status_code, 400)

    def test_an_api_token_works_until_it_is_removed_or_the_password_is_reset(self):
        admin = self.admin()
        member, member_id = self.member(admin)

        def with_token(token):
            return self.client().get("/api/items", headers={"Authorization": f"Bearer {token}"}).status_code

        first = member.post("/api/auth/tokens", json={"name": "Claude"}).json()
        second = member.post("/api/auth/tokens", json={"name": "Postman"}).json()
        self.assertEqual((with_token(first["token"]), with_token("fm_wrong")), (200, 401))
        refused = self.client().get("/api/auth/tokens", headers={"Authorization": f"Bearer {first['token']}"})
        self.assertEqual(refused.status_code, 403)  # a token cannot make or see tokens
        member.delete(f"/api/auth/tokens/{first['id']}")
        self.assertEqual((with_token(first["token"]), with_token(second["token"])), (401, 200))

        reset = admin.patch(f"/api/auth/users/{member_id}", json={"password": "temporary one"})
        self.assertIsNotNone(reset.json()["password_reset_at"])
        self.assertEqual((with_token(second["token"]), member.get("/api/items").status_code), (401, 401))

    def test_another_website_cannot_use_the_cookie(self):
        admin = self.admin()
        reply = admin.post("/api/folders", json={"name": "x"}, headers={"Origin": "http://localhost:9999"})
        self.assertEqual(reply.status_code, 403)
        own = admin.post("/api/auth/tokens", json={"name": "a"}, headers={"Origin": "http://localhost:5174"})
        self.assertEqual(own.status_code, 201)
