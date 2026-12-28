"""Project folders: only changed text is embedded, and the files are never changed."""
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from fastapi.testclient import TestClient

import main
from db.bin import Bin
from db.database import get_db
from document.code_sections import split_code
from project import watcher
from project.sync import sync
from search import rag
from tests.support import DatabaseTest, vector

LONG = "\n".join(f"    value_{i} = compute({i})" for i in range(20))
APP = f"import os\n\n\ndef first():\n{LONG}\n\n\ndef second():\n{LONG}\n\n\n# about third\ndef third():\n{LONG}\n"


class ProjectTest(DatabaseTest):
    """A small project folder, without any tests of its own."""

    def setUp(self):
        super().setUp()
        main.app.dependency_overrides[get_db] = lambda: self.cur
        self.addCleanup(main.app.dependency_overrides.clear)
        self.use(patch.object(watcher, "check_now"))
        self.client = TestClient(main.app)
        self.sent = []  # every text that was embedded
        self.embed = self.use(patch.object(rag, "embed_texts", side_effect=self._embed_chunks))
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve() / "my-app"
        self.write("src/app.py", APP)
        self.write("README.md", "# My app\n\nIt bakes bread.")

    def _embed_chunks(self, texts, prefix):
        self.sent += texts
        return [vector(0.5) for _ in texts]

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def call(self, method, url, status=200, /, **body):
        # the routes save their work at once, which must not end the test's transaction
        with patch("psycopg.Connection.commit"):
            reply = self.client.request(method, f"/api{url}", json=body or None)
        self.assertEqual(reply.status_code, status, reply.text)
        return reply.json()

    def open(self):
        project = self.call("POST", "/projects", 201, path=str(self.root))
        sync(project["id"])
        return project["id"]

    def update(self, project):
        """The texts that one more round embeds."""
        self.sent.clear()
        sync(project)
        return list(self.sent)

    def files(self, project):
        """Path in the project -> status, from the folders the app would show."""
        found = {}

        def walk(folder, path):
            items = self.call("GET", f"/items?folder_id={folder}")
            for file in items["files"]:
                found[path + file["display_name"]] = file["index_status"]
            for child in items["folders"]:
                walk(child["id"], f"{path}{child['name']}/")
        walk(project, "")
        return found

    def file_id(self, name):
        return self.cur.execute("SELECT id FROM files WHERE display_name = %s;", (name,)).fetchone()["id"]


class Projects(ProjectTest):
    def test_only_the_changed_function_is_embedded_again(self):
        project = self.open()
        self.assertEqual(self.files(project), {"src/app.py": "ready", "README.md": "ready"})
        self.assertGreaterEqual(len(self.sent), 4)
        self.assertEqual(self.update(project), [])

        self.write("src/app.py", APP.replace("def second():", "def second():\n    changed = True"))
        again = self.update(project)
        self.assertEqual(len(again), 1)
        self.assertIn("changed = True", again[0])
        state = self.call("GET", "/projects")[0]
        self.assertEqual((state["last_update"]["files"], state["last_update"]["embedded"]), (1, 1))

        # new lines at the top move everything below, but its text is the same
        self.write("src/app.py", "import sys\n" + APP)
        self.assertLessEqual(len(self.update(project)), 2)

    def test_a_new_time_or_place_embeds_nothing(self):
        project = self.open()
        os.utime(self.root / "src/app.py", (1, 1))
        self.assertEqual(self.update(project), [])
        (self.root / "lib").mkdir()
        (self.root / "src/app.py").rename(self.root / "lib/app.py")
        self.assertEqual(self.update(project), [])
        self.assertEqual(self.files(project), {"lib/app.py": "ready", "README.md": "ready"})
        self.assertEqual([f["name"] for f in self.call("GET", f"/items?folder_id={project}")["folders"]], ["lib"])
        (self.root / "README.md").unlink()
        self.update(project)
        self.assertEqual(set(self.files(project)), {"lib/app.py"})

    def test_secrets_are_never_listed_and_generated_files_not_searched(self):
        for name in (".env", ".env.local", "deploy/server.pem", "id_rsa", "node_modules/x/index.js"):
            self.write(name, "PASSWORD=madeup")
        self.write(".env.example", "PASSWORD=")
        self.write("package-lock.json", "{}")
        self.write("logo.png", b"\x89PNG\0\0")
        self.write("tsconfig.json", '{ // a comment\n "strict": true }')
        project = self.open()
        self.assertEqual(self.files(project), {
            ".env.example": "ready", "package-lock.json": "skipped", "logo.png": "indexing",
            "tsconfig.json": "ready", "README.md": "ready", "src/app.py": "ready"})
        self.assertFalse(any("madeup" in text for text in self.sent))
        self.assertEqual(self.update(project), [])  # the logo waits for project/media.py

    def test_gitignore_is_followed(self):
        self.write(".gitignore", "private/\n*.tmp\n")
        self.write("private/plan.md", "secret plan")
        self.write("a.tmp", "x")
        try:
            subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("Git is not installed")
        self.assertEqual(set(self.files(self.open())), {".gitignore", "src/app.py", "README.md"})

    def test_project_files_cannot_be_changed_or_deleted_here(self):
        project = self.open()
        app, folder = self.file_id("app.py"), self.call("GET", f"/items?folder_id={project}")["folders"][0]["id"]
        own = self.folder("Notes")
        for method, path, body in (
            ("DELETE", f"/files/{app}", {}), ("PATCH", f"/files/{app}/rename", {"name": "b.py"}),
            ("PATCH", f"/files/{app}/move", {"target_folder_id": str(own)}),
            ("DELETE", f"/folders/{folder}", {}), ("DELETE", f"/folders/{project}", {}),
            ("PATCH", f"/folders/{folder}/rename", {"name": "x"}),
            ("PATCH", f"/folders/{project}/move", {"target_folder_id": str(own)}),
            ("PATCH", f"/folders/{own}/move", {"target_folder_id": str(folder)}),
            ("POST", "/folders/", {"name": "x", "parent_id": str(folder)}),
        ):
            self.call(method, path, 409, **body)
        self.call("PATCH", f"/folders/{project}/rename", name="Bakery app")
        # even if one did get into the Bin, emptying it leaves the real file alone
        Bin(self.cur).put_file({"id": app, "folder_id": folder})
        self.call("DELETE", "/bin")
        self.assertTrue((self.root / "src/app.py").exists())

    def test_removing_a_project_leaves_the_folder(self):
        project = self.open()
        self.call("DELETE", f"/projects/{project}")
        self.assertEqual(self.call("GET", "/projects"), [])
        for table in ("files", "document_chunks", "folders"):
            where = "WHERE name <> 'Bin'" if table == "folders" else ""
            self.assertEqual(self.cur.execute(f"SELECT count(*) AS n FROM {table} {where};").fetchone()["n"], 0)
        self.assertEqual((self.root / "src/app.py").read_text(), APP)

    def test_a_missing_folder_or_model_loses_nothing(self):
        self.embed.side_effect = URLError("refused")
        project = self.open()
        self.assertEqual(self.call("GET", "/projects")[0]["status"], "waiting")
        self.embed.side_effect = self._embed_chunks
        sync(project)
        state = self.call("GET", "/projects")[0]
        self.assertEqual((state["status"], state["searchable"], state["error"]), ("ready", 2, None))
        self.root.rename(self.root.with_name("elsewhere"))
        sync(project)
        state = self.call("GET", "/projects")[0]
        self.assertEqual((state["status"], state["files"]), ("missing", 2))

    def test_wrong_folders_are_refused(self):
        self.open()
        self.call("POST", "/projects", 409, path=str(self.root / "src"))
        for path in ("src", str(self.root / "nope"), self.root.anchor, str(Path.home())):
            self.call("POST", "/projects", 400, path=path)

    def test_other_websites_cannot_use_the_server(self):
        reply = self.client.get("/api/projects", headers={"Host": "evil.example"})
        self.assertEqual(reply.status_code, 400)


class CodeSections(DatabaseTest):
    def starts(self, text):
        return [section.split("\n")[0] for section in split_code(text)]

    def test_each_definition_starts_a_section(self):
        body = "\n  line();" * 40
        self.assertEqual(self.starts(
            f"import a from 'a'\n\nconst LIMIT = 3\n{'// note ' * 40}\n\n/** Adds */\nexport default function add() {{{body}\n}}\n\n"
            f"export const useIt = () => {{{body}\n}}\n\nclass Box {{{body}\n}}\n"),
            ["import a from 'a'", "/** Adds */", "export const useIt = () => {", "class Box {"])
        self.assertEqual(self.starts(APP), ["import os", "def first():", "def second():", "# about third"])

    def test_nothing_is_lost(self):
        for text in (APP, "just text\n\nmore", "body {\n  color: red;\n}\n", "def a(): pass\ndef b(): pass"):
            joined = "".join("\n".join(split_code(text)).split())
            self.assertEqual(joined, "".join(text.split()))
