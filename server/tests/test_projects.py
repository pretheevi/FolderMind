"""Project folders: only changed text is embedded, and files change only when the user asks."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from fastapi.testclient import TestClient

import main
from db.bin import Bin
from db.database import get_db
from db.migrate import STATEMENTS
from db.projects import Projects as ProjectTable
from document.code_sections import split_code
from db.projects import PROJECTS_ID
from project import files as project_files
from project import watcher
from project.sync import sync
from routes import projects as project_routes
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
        self.use(patch("settings.LOCAL_PROJECTS", True))  # how these tests add one
        self.client = TestClient(main.app)
        self.sent = []  # every text that was embedded
        self.embed = self.use(patch.object(rag, "embed_texts", side_effect=self._embed_chunks))
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.projects = Path(directory.name).resolve() / "projects"
        for module in (project_files, project_routes):
            self.use(patch.object(module, "PROJECTS_DIR", self.projects))
        self.storage = Path(directory.name).resolve() / "storage"
        self.storage.mkdir()
        self.use(patch.object(project_files, "storage_path",
                              lambda file_id, name: f"{self.storage.as_posix()}/{file_id}{Path(name).suffix}"))
        self.root = self.projects / "my-app"  # is there already, so it is not copied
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

    def test_what_cannot_be_changed_in_a_project(self):
        project = self.open()
        app, folder = self.file_id("app.py"), self.call("GET", f"/items?folder_id={project}")["folders"][0]["id"]
        own = self.folder("Notes")
        for method, path, body in (
            ("PATCH", f"/files/{app}/rename", {"name": "b.py"}),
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
            where = "WHERE name NOT IN ('Bin', 'Projects')" if table == "folders" else ""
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

    def test_the_projects_folder_is_fixed(self):
        own = self.folder("Aaa")
        project = self.open()
        self.assertEqual([f["name"] for f in self.call("GET", "/items")["folders"]], ["Projects", "Aaa"])
        self.assertEqual([f["name"] for f in self.call("GET", f"/items?folder_id={PROJECTS_ID}")["folders"]], ["my-app"])
        self.assertEqual(str(rag.find_folder("/Projects/my-app")), project)
        file = self.file("a.txt", [("text", 0.5)]) and self.file_id("a.txt")
        fixed = str(PROJECTS_ID)
        for method, path, body in (
            ("DELETE", f"/folders/{fixed}", {}), ("PATCH", f"/folders/{fixed}/rename", {"name": "x"}),
            ("PATCH", f"/folders/{fixed}/move", {"target_folder_id": str(own)}),
            ("PATCH", f"/folders/{own}/move", {"target_folder_id": fixed}),
            ("POST", "/folders/", {"name": "x", "parent_id": fixed}),
            ("PATCH", f"/files/{file}/move", {"target_folder_id": fixed}),
            ("POST", f"/files/{file}/copy", {"target_folder_id": fixed}),
        ):
            self.call(method, path, 409, **body)
        reply = self.client.post("/api/files/upload", files={"file": ("c.txt", b"hi")}, data={"folder_id": fixed})
        self.assertEqual(reply.status_code, 409)

    def test_older_databases_get_the_folder_and_keep_their_projects(self):
        project = self.open()
        self.cur.execute("UPDATE folders SET parent_id = NULL WHERE id = %s;", (project,))
        self.cur.execute("DELETE FROM folders WHERE id = %s;", (PROJECTS_ID,))
        for statement in STATEMENTS:
            self.cur.execute(statement)
        self.assertEqual(str(rag.find_folder("/Projects/my-app")), project)
        self.assertEqual(self.update(project), [])

    def elsewhere(self):
        """A project that is not in projects/, with a Git history."""
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        source = Path(directory.name).resolve() / "shop"
        shutil.copytree(self.root, source)
        for name in ("node_modules/x/index.js", ".env"):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text("x")
        git = ["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        for command in (["init", "-q"], ["add", "src"], ["commit", "-qm", "First"]):
            subprocess.run([*git, *command], check=True, capture_output=True)
        return source

    def test_a_project_from_elsewhere_is_copied_with_its_history(self):
        source = self.elsewhere()
        project = self.call("POST", "/projects", 201, path=str(source))
        copy = self.projects / "shop"
        self.assertEqual(project["root"], copy.as_posix())
        log = subprocess.run(["git", "-C", str(copy), "log", "--format=%s"], capture_output=True, text=True, check=True)
        self.assertEqual(log.stdout.strip(), "First")
        self.assertEqual((copy / ".env").read_text(), "x")  # kept, but never listed
        self.assertFalse((copy / "node_modules").exists())
        self.assertTrue((source / "node_modules/x/index.js").exists())  # the original is as it was
        self.assertEqual(sorted(p.name for p in self.projects.iterdir()), ["my-app", "shop"])
        self.call("POST", "/projects", 409, path=str(source))  # there is one with that name
        sync(project["id"])
        self.assertEqual(self.files(project["id"]), {"src/app.py": "ready", "README.md": "ready"})

    def test_a_project_opened_elsewhere_by_an_older_version_is_brought_in(self):
        source = self.elsewhere()
        project = ProjectTable(self.cur).add("My shop", source.as_posix())
        sync(project)
        added = self.call("POST", "/projects", 201, path=str(source))
        self.assertEqual((added["id"], added["name"], added["root"]),
                         (str(project), "My shop", (self.projects / "shop").as_posix()))
        self.assertEqual(self.update(project), [])  # nothing is read again
        self.assertEqual(self.files(project), {"src/app.py": "ready", "README.md": "ready"})
        paths = self.cur.execute("SELECT disk_path FROM files WHERE project_id = %s;", (project,)).fetchall()
        self.assertTrue(all(Path(p["disk_path"]).is_relative_to(self.projects) for p in paths))

    def test_a_copy_that_fails_leaves_nothing_behind(self):
        source = self.elsewhere()
        with patch.object(shutil, "copytree", side_effect=OSError("disk full")):
            self.call("POST", "/projects", 409, path=str(source))
        with patch.object(ProjectTable, "add", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.call("POST", "/projects", path=str(source))
        self.assertEqual([p.name for p in self.projects.iterdir()], ["my-app"])
        self.call("POST", "/projects", 409, path=str(self.projects.parent))  # projects/ is in there

    def test_a_project_without_git_inside_a_repository_that_ignores_it(self):
        subprocess.run(["git", "init", "-q", str(self.projects.parent)], check=True, capture_output=True)
        (self.projects.parent / ".gitignore").write_text("/projects/")
        self.assertEqual(set(self.files(self.open())), {"src/app.py", "README.md"})

    def test_other_websites_cannot_use_the_server(self):
        reply = self.client.get("/api/projects", headers={"Host": "evil.example"})
        self.assertEqual(reply.status_code, 400)


class ProjectFiles(ProjectTest):
    """Files that are moved, copied and deleted in the app, really on disk."""

    def setUp(self):
        super().setUp()
        self.project = self.open()
        self.app = self.file_id("app.py")
        self.src = rag.find_folder("/Projects/my-app/src")
        self.own = self.folder("Notes")
        self.sent.clear()

    def move(self, file, folder, status=200):
        return self.call("PATCH", f"/files/{file}/move", status, target_folder_id=folder and str(folder))

    def copy(self, file, folder, status=200):
        return self.call("POST", f"/files/{file}/copy", status, target_folder_id=folder and str(folder))

    def on_disk(self):
        return {p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()}

    def stored(self, name, text="My own note."):
        """An uploaded file, in storage/."""
        self.file(name, [(text, 0.5)], self.own)
        file_id = self.file_id(name)
        path = Path(project_files.storage_path(file_id, name))
        path.write_text(text)
        self.cur.execute("UPDATE files SET disk_path = %s, index_status = 'ready' WHERE id = %s;", (path.as_posix(), file_id))
        return file_id

    def chunks(self, file):
        return self.cur.execute("SELECT count(*) AS n FROM document_chunks WHERE file_id = %s;", (file,)).fetchone()["n"]

    def test_moving_inside_a_project(self):
        before = self.chunks(self.app)
        self.move(self.app, self.project)
        self.assertEqual(self.on_disk(), {"app.py", "README.md"})
        self.assertEqual(self.files(self.project), {"app.py": "ready", "README.md": "ready"})  # src is empty, so gone
        self.assertEqual(self.update(self.project), [])
        self.assertEqual((self.file_id("app.py"), self.chunks(self.app)), (self.app, before))

    def test_moving_out_and_in_again(self):
        before = self.chunks(self.app)
        self.move(self.app, self.own)
        self.assertEqual(self.on_disk(), {"README.md"})
        self.assertEqual(self.call("GET", f"/files/{self.app}/text")["file_name"], "app.py")
        self.assertEqual(self.update(self.project), [])
        self.assertEqual(self.chunks(self.app), before)
        self.call("PATCH", f"/files/{self.app}/rename", name="b.py")  # it is an ordinary file now
        self.move(self.app, self.project)
        self.assertEqual(self.on_disk(), {"README.md", "b.py"})
        self.update(self.project)
        self.assertEqual(self.files(self.project), {"README.md": "ready", "b.py": "ready"})
        self.assertEqual(list(self.storage.iterdir()), [])

    def test_an_uploaded_file_moved_in_embeds_only_what_is_new(self):
        note = self.stored("note.md")
        self.move(note, self.src)
        self.assertEqual((self.root / "src/note.md").read_text(), "My own note.")
        self.assertEqual(self.update(self.project), [])
        self.assertEqual(self.files(self.project)["src/note.md"], "ready")

    def test_copying(self):
        self.copy(self.app, self.project)
        self.copy(self.app, self.src)
        self.copy(self.app, self.src)
        self.copy(self.stored("note.md"), self.src)
        outside = self.copy(self.app, self.own)  # an ordinary file, in the server's storage/
        self.addCleanup(Path(outside["disk_path"]).unlink)
        self.assertEqual(self.on_disk(), {"README.md", "app.py", "src/app.py", "src/Copy of app.py",
                                          "src/Copy of app (2).py", "src/note.md"})
        self.update(self.project)
        self.assertEqual(self.files(self.project), dict.fromkeys(self.on_disk(), "ready"))
        self.assertEqual({f["display_name"] for f in self.call("GET", f"/items?folder_id={self.own}")["files"]},
                         {"note.md", "Copy of app.py"})

    def test_the_bin_and_back(self):
        before = self.chunks(self.app)
        self.call("DELETE", f"/files/{self.app}")
        self.assertEqual(self.on_disk(), {"README.md"})
        self.assertEqual(self.call("GET", "/bin")[0]["old_path"], "/Projects/my-app/src")
        self.update(self.project)
        self.assertEqual(self.files(self.project), {"README.md": "ready"})
        shutil.rmtree(self.root / "src")  # restoring makes it again
        self.call("POST", f"/bin/{self.app}/restore")
        self.assertEqual((self.root / "src/app.py").read_text(), APP)
        self.assertEqual(self.files(self.project), {"src/app.py": "ready", "README.md": "ready"})
        self.assertEqual(self.update(self.project), [])
        self.assertEqual(self.chunks(self.app), before)

        self.call("DELETE", f"/files/{self.app}")
        self.write("src/app.py", "another = 1")  # made in the meantime, and never replaced
        self.update(self.project)
        self.call("POST", f"/bin/{self.app}/restore")
        self.assertEqual(self.on_disk(), {"src/app.py", "src/app (2).py", "README.md"})
        self.assertEqual((self.root / "src/app.py").read_text(), "another = 1")

    def test_deleting_for_good_and_after_the_project_is_gone(self):
        readme = self.file_id("README.md")
        self.call("DELETE", f"/files/{self.app}")
        self.call("DELETE", f"/files/{readme}")
        self.call("DELETE", f"/bin/{self.app}")
        self.assertEqual([p.stem for p in self.storage.iterdir()], [str(readme)])
        self.call("DELETE", f"/projects/{self.project}")
        self.assertEqual(self.call("GET", "/bin")[0]["old_path"], "/")
        self.assertIsNone(self.call("POST", f"/bin/{readme}/restore")["folder_id"])
        self.assertEqual(self.on_disk(), set())

    def test_a_file_that_was_not_read_yet_is_read_when_it_comes_back(self):
        new = self.write("new.md", "Quite new.")
        self.embed.side_effect = URLError("refused")
        self.update(self.project)
        file = self.file_id("new.md")
        self.move(file, self.own, 409)
        self.call("DELETE", f"/files/{file}")
        self.assertFalse(new.exists())
        self.call("POST", f"/bin/{file}/restore")
        self.embed.side_effect = self._embed_chunks
        self.update(self.project)
        self.assertEqual(self.files(self.project)["new.md"], "ready")

    def test_what_is_refused_changes_nothing(self):
        (self.root / ".gitignore").write_text("*.tmp\n")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        self.write("app.py", "other = 1")
        self.update(self.project)
        before = self.on_disk()
        self.move(self.app, self.project, 409)  # there is another app.py
        note = self.stored("note.md")
        # left out by .gitignore, a secret, a way out of the project, not a name on Windows
        for name in ("x.tmp", "secrets.txt", "..\\..\\out.md", "a:b.md"):
            self.call("PATCH", f"/files/{note}/rename", name=name)
            self.move(note, self.src, 409)
            self.copy(note, self.src, 409)
        self.assertEqual(self.on_disk(), before)
        self.assertEqual([p.stem for p in self.storage.iterdir()], [str(note)])

        with patch.object(Bin, "put_file", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.call("DELETE", f"/files/{self.app}")  # the disk goes back when the database fails
        with patch.object(shutil, "move", side_effect=PermissionError(13, "in use")):
            self.call("DELETE", f"/files/{self.app}", 409)
        self.assertEqual(self.on_disk(), before)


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
