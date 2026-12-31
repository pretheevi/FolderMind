import tempfile
from pathlib import Path

from project import disk, watcher
from routes import uploads
from tests.support import patch
from tests.test_spaces import SpacesTest


class Uploads(SpacesTest):
    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.projects = Path(directory.name).resolve()
        self.use(patch.object(disk, "PROJECTS_DIR", self.projects))
        self.use(patch.object(watcher, "check_now"))
        # the routes save their work at once, which must not end the test's transaction
        self.use(patch("psycopg.Connection.commit"))

    def upload(self, client, files, shared=False, name="app"):
        reply = client.post("/api/projects/uploads", json={"name": name, "shared": shared})
        if reply.status_code != 201:
            return reply
        upload = reply.json()["id"]
        for path, text in files.items():
            sent = client.put(f"/api/projects/uploads/{upload}/files", params={"path": path}, content=text)
            self.assertEqual(sent.status_code, 200, sent.text)
        return client.post(f"/api/projects/uploads/{upload}/finish")

    def test_a_project_of_ones_own_is_private(self):
        reply = self.upload(self.ann, {"src/app.py": "print(1)", ".env": "KEY=1", ".git/config": "x"})
        self.assertEqual(reply.status_code, 201, reply.text)
        kept = sorted(p.relative_to(self.projects).as_posix() for p in self.projects.rglob("*") if p.is_file())
        self.assertEqual(kept, ["app/src/app.py"])
        self.assertEqual([p["name"] for p in self.ann.get("/api/projects").json()], ["app"])
        for other in (self.ben, self.admin):
            self.assertEqual(other.get("/api/projects").json(), [])
            self.assertEqual(other.delete(f"/api/projects/{reply.json()['id']}").status_code, 404)
        folder = self.id_of(self.ann, "Projects", self.anns)
        self.assertEqual(self.ann.delete(f"/api/folders/{folder}").status_code, 409)  # fixed
        self.assertEqual(self.ann.delete(f"/api/projects/{reply.json()['id']}").status_code, 200)
        self.assertFalse((self.projects / "app").exists())

    def test_only_an_editor_uploads_to_shared_space(self):
        self.assertEqual(self.upload(self.ann, {"a.py": "1"}, shared=True).status_code, 403)
        editor = self.client("ed", "editor")
        self.assertEqual(self.upload(editor, {"a.py": "1"}, shared=True).status_code, 201)
        self.assertEqual([p["name"] for p in self.ben.get("/api/projects").json()], ["app"])
        second = self.upload(self.ann, {"a.py": "2"})  # the same name is another folder
        self.assertEqual(second.status_code, 201, second.text)
        self.assertTrue((self.projects / "app (2)").is_dir())

    def test_only_an_editor_moves_a_project_into_shared_space(self):
        shared = self.id_of(self.ann, "Shared Space")
        anns = self.upload(self.ann, {"a.py": "1"}).json()["id"]
        refused = self.ann.patch(f"/api/folders/{anns}/move", json={"target_folder_id": shared})
        self.assertEqual(refused.status_code, 403)

        editor = self.client("ed", "editor")
        other = editor.patch(f"/api/folders/{anns}/move", json={"target_folder_id": shared})
        self.assertEqual(other.status_code, 404)  # not theirs
        mine = self.upload(editor, {"b.py": "2"}, name="tool").json()["id"]
        self.assertEqual(self.ben.get("/api/projects").json(), [])
        moved = editor.patch(f"/api/folders/{mine}/move", json={"target_folder_id": shared})
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual([p["name"] for p in self.ben.get("/api/projects").json()], ["tool"])
        self.assertEqual([f["display_name"] for f in self.ben.get(f"/api/items?folder_id={mine}").json()["files"]], [])
        home = self.id_of(editor, "My Space")
        back = editor.patch(f"/api/folders/{mine}/move", json={"target_folder_id": home})
        self.assertEqual(back.status_code, 409)

    def test_a_path_cannot_leave_the_project(self):
        upload = self.ann.post("/api/projects/uploads", json={"name": "x"}).json()["id"]
        for path in ("../out.txt", "/etc/x", "a/../../x", "a\\b"):
            reply = self.ann.put(f"/api/projects/uploads/{upload}/files", params={"path": path}, content="x")
            self.assertEqual(reply.status_code, 400, path)
        other = self.ben.put(f"/api/projects/uploads/{upload}/files", params={"path": "a"}, content="x")
        self.assertEqual(other.status_code, 404)

    def test_adding_by_a_path_on_the_server_is_off(self):
        reply = self.admin.post("/api/projects", json={"path": str(self.projects)})
        self.assertEqual(reply.status_code, 404)

    def test_the_first_account_of_a_public_server_needs_the_key(self):
        self.cur.execute("DELETE FROM users;")
        from fastapi.testclient import TestClient
        import main
        client = TestClient(main.app)
        account = {"username": "first", "password": "correct horse"}
        with patch.object(uploads.spaces, "viewer_id", return_value=None), \
                patch("settings.PUBLIC", True), patch("settings.SETUP_KEY", "the key"):
            self.assertEqual(client.post("/api/auth/setup", json=account).status_code, 403)
            self.assertEqual(client.post("/api/auth/setup", json={**account, "setup_key": "the key"}).status_code, 201)
