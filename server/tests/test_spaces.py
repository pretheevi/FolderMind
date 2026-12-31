"""One user must never see or change what is in another's My Space."""
from fastapi.testclient import TestClient

import main
import mcp_server
from db import spaces
from db.database import get_db
from routes import auth
from routes.access import current_user
from search import map_builder, row_count, row_query
from tests.support import DatabaseTest, patch

PASSWORD = "correct horse"  # a made-up one
NOWHERE = "00000000-0000-0000-0000-000000000000"


class SpacesTest(DatabaseTest):
    """An admin, two members and a private file of Ann's, without any tests of its own."""

    def setUp(self):
        super().setUp()
        for target in (row_count, row_query, mcp_server, map_builder.rag):
            self.use(patch.object(target, "db_session", map_builder.rag.db_session))
        main.app.dependency_overrides.pop(current_user, None)
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        auth._failed.clear()
        self.addCleanup(spaces.viewer.set, None)
        for name in ("alpha.txt", "beta.txt", "gamma.txt", "delta.txt"):
            self.file(name, [(f"shared words {name}", 0.9)])  # there before the spaces
        spaces.adopt(self.cur)
        self.admin = self.client("boss", "admin")
        self.ann = self.client("ann", "member")
        self.ben = self.client("ben", "member")
        self.anns = self.id_of(self.ann, "My Space")
        self.secret = self.stored("secret.txt", self.anns)

    def client(self, name, role):
        auth.add_user(self.cur, name, PASSWORD, role, temporary=False)
        client = TestClient(main.app)
        self.assertEqual(client.post("/api/auth/login", json={"username": name, "password": PASSWORD}).status_code, 200)
        return client

    def id_of(self, client, name, folder=""):
        items = client.get("/api/items" + (f"?folder_id={folder}" if folder else "")).json()
        rows = [*items["folders"], *items["files"]]
        return next(i["id"] for i in rows if i.get("name", i.get("display_name")) == name)

    def stored(self, name, folder):
        [chunk] = self.file(name, [(f"private words {name}", 0.95)], folder)
        return str(self.cur.execute("SELECT file_id FROM document_chunks WHERE id = %s;", (chunk,)).fetchone()["file_id"])

    def found(self, client, **body):
        reply = client.post("/api/search", json={"question": "words", **body})
        self.assertEqual(reply.status_code, 200, reply.text)
        return {c["file_name"] for c in reply.json()["chunks"]}

class Spaces(SpacesTest):
    def test_what_was_there_is_shared_and_each_user_has_their_own_space(self):
        top = [f["name"] for f in self.ann.get("/api/items").json()["folders"]]
        self.assertEqual(top, ["Shared Space", "My Space"])
        shared = self.id_of(self.ben, "Shared Space")
        self.assertEqual(len(self.ben.get(f"/api/items?folder_id={shared}").json()["files"]), 4)
        self.assertNotEqual(self.id_of(self.ben, "My Space"), self.anns)

    def test_only_the_owner_finds_or_opens_a_private_file(self):
        self.assertIn("secret.txt", self.found(self.ann))
        for other in (self.ben, self.admin):
            self.assertNotIn("secret.txt", self.found(other))
            self.assertEqual(self.found(other, folder_id=self.anns), set())
            self.assertEqual(other.get(f"/api/items?folder_id={self.anns}").status_code, 404)
            for path in ("content", "text", "outline", "sheets", "transcript", f"pictures/{NOWHERE}"):
                self.assertEqual(other.get(f"/api/files/{self.secret}/{path}").status_code, 404, path)
            self.assertEqual(other.get(f"/api/folders/{self.anns}/download").status_code, 404)
            for reply in (other.post("/api/rows", json={}), other.post("/api/count", json={"keywords": ["private"]})):
                self.assertNotIn("secret.txt", reply.text)
        self.assertEqual(self.ben.post("/api/search", json={"question": "x", "folder_path": "/My Space"}).status_code, 200)
        self.assertNotIn("secret.txt", self.found(self.ben, folder_path="/My Space"))

    def test_nobody_else_can_change_a_private_file(self):
        mine = self.id_of(self.ben, "My Space")
        for other in (self.ben, self.admin):
            file = f"/api/files/{self.secret}"
            replies = [
                other.patch(f"{file}/rename", json={"name": "x.txt"}), other.delete(file),
                other.patch(f"{file}/move", json={"target_folder_id": mine}),
                other.post(f"{file}/copy", json={"target_folder_id": mine}),
                other.post("/api/folders/", json={"name": "x", "parent_id": self.anns}),
                other.patch(f"/api/folders/{self.anns}/rename", json={"name": "x"}),
                other.delete(f"/api/folders/{self.anns}"),
            ]
            self.assertEqual([r.status_code for r in replies], [404] * len(replies))

    def test_members_read_shared_space_but_only_editors_change_it(self):
        shared = self.id_of(self.ann, "Shared Space")
        file = self.id_of(self.ann, "alpha.txt", shared)
        refused = [
            self.ann.delete(f"/api/files/{file}"), self.ann.patch(f"/api/files/{file}/rename", json={"name": "x.txt"}),
            self.ann.patch(f"/api/files/{file}/move", json={"target_folder_id": self.anns}),
            self.ann.patch(f"/api/files/{self.secret}/move", json={"target_folder_id": shared}),
            self.ann.post("/api/folders/", json={"name": "x", "parent_id": shared}),
        ]
        self.assertEqual([r.status_code for r in refused], [403] * len(refused))
        editor = self.client("ed", "editor")
        self.assertEqual(editor.post("/api/folders/", json={"name": "x", "parent_id": shared}).status_code, 200)
        self.assertEqual(editor.delete(f"/api/folders/{shared}").status_code, 409)  # fixed
        self.assertEqual(self.ann.delete(f"/api/folders/{self.anns}").status_code, 409)

    def test_a_folder_made_at_the_top_is_private(self):
        made = self.ann.post("/api/folders/", json={"name": "notes"}).json()
        self.assertEqual(made["parent_id"], self.anns)

    def test_the_bin_keeps_private_files_private(self):
        self.assertEqual(self.ann.delete(f"/api/files/{self.secret}").status_code, 200)
        for other in (self.ben, self.admin):
            self.assertEqual(other.get("/api/bin").json(), [])
            self.assertEqual(other.get(f"/api/files/{self.secret}/content").status_code, 404)
            self.assertEqual(other.post(f"/api/bin/{self.secret}/restore").status_code, 404)
            self.assertEqual(other.delete(f"/api/bin/{self.secret}").status_code, 404)
            other.delete("/api/bin")
        [item] = self.ann.get("/api/bin").json()
        self.assertEqual(item["old_path"], "/My Space")
        self.assertEqual(self.ann.post(f"/api/bin/{self.secret}/restore").json()["folder_id"], self.anns)

    def test_the_file_map_shows_each_user_only_what_they_may_see(self):
        map_builder.build()

        def names(client):
            files = client.get("/api/file-map").json()["files"]
            listed = {f["id"] for f in files}
            self.assertTrue(all(n["id"] in listed for f in files for n in f["near"]))
            return {f["name"] for f in files}

        self.assertIn("secret.txt", names(self.ann))
        self.assertNotIn("secret.txt", names(self.ben))
        self.assertNotIn("secret.txt", names(self.admin))
        saved = self.cur.execute("SELECT points FROM file_map;").fetchone()["points"]
        self.assertFalse(any(n["id"] == self.secret for key, point in saved.items() if key != self.secret
                             for n in point["near"]))

    def test_the_mcp_server_sees_only_shared_space_without_a_token(self):
        spaces.viewer.set(None)
        self.assertNotIn("secret.txt", mcp_server.search_documents("words"))
        token = self.ann.post("/api/auth/tokens", json={"name": "mcp"}).json()["token"]
        with patch.dict("os.environ", {"FOLDERMIND_TOKEN": token}):
            mcp_server.sign_in()
        self.assertIn("secret.txt", mcp_server.search_documents("words"))
