"""Projects: folders on this computer that are shown and searched where they are.

A project is a folder in "Projects", a fixed folder like the Bin, and everything in it
carries its project_id. The files belong to the user, not to FolderMind: they change only
when the user moves, copies or deletes one in the app, see project/files.py. Only the
list of files and their chunks are in the database."""
from uuid import UUID

import psycopg
from psycopg.rows import DictRow

from db.bin import Bin

PROJECTS_ID = UUID("00000000-0000-0000-0000-0000000c0de5")

PROJECT_SQL = """
    SELECT p.folder_id AS id, d.name, p.root, p.status, p.error, p.revision, p.last_update,
           count(f.id) AS files,
           count(f.id) FILTER (WHERE f.index_status = 'ready') AS searchable,
           count(f.id) FILTER (WHERE f.index_status = 'indexing' AND NOT f.media_waiting) AS waiting,
           -- pictures, recordings, videos and documents with pictures, read more slowly
           count(f.id) FILTER (WHERE f.media_waiting) AS media_waiting
    FROM projects p
    JOIN folders d ON d.id = p.folder_id
    LEFT JOIN files f ON f.project_id = p.folder_id
    {where}
    GROUP BY p.folder_id, d.name ORDER BY d.name;
"""


class Projects:
    def __init__(self, db: psycopg.Cursor[DictRow]):
        self.db = db

    def all(self) -> list[DictRow]:
        return self.db.execute(PROJECT_SQL.format(where="")).fetchall()

    def get(self, project_id: UUID) -> DictRow | None:
        return self.db.execute(
            PROJECT_SQL.format(where="WHERE p.folder_id = %s"), (project_id,)).fetchone()

    def add(self, name: str, root: str, parent_id: UUID = PROJECTS_ID, uploaded: bool = False) -> UUID:
        free = Bin(self.db).free_name("folder", name, parent_id)
        project_id = self.db.execute(
            "INSERT INTO folders (name, parent_id) VALUES (%s, %s) RETURNING id;",
            (free, parent_id)).fetchone()["id"]
        self.db.execute("INSERT INTO projects (folder_id, root, uploaded) VALUES (%s, %s, %s);",
                        (project_id, root, uploaded))
        self.db.execute("UPDATE folders SET project_id = id WHERE id = %s;", (project_id,))
        return project_id

    def relocate(self, project_id: UUID, root: str) -> None:
        """The same files are in another folder now, so nothing has to be read again."""
        self.db.execute(
            """UPDATE files f SET disk_path = %s || substr(f.disk_path, length(p.root) + 1)
               FROM projects p WHERE p.folder_id = %s AND f.project_id = p.folder_id;""", (root, project_id))
        self.db.execute("UPDATE projects SET root = %s, revision = revision + 1 WHERE folder_id = %s;",
                        (root, project_id))

    def cut_outs(self, project_id: UUID) -> list[str]:
        """Pictures that FolderMind made from the project's files, in storage/."""
        return [row["disk_path"] for row in self.db.execute(
            """SELECT p.disk_path FROM pictures p JOIN files f ON f.id = p.file_id
               WHERE f.project_id = %s AND p.disk_path IS NOT NULL;""", (project_id,)).fetchall()]

    def forget(self, project_id: UUID) -> bool:
        """Removes a project from FolderMind. Its files on disk stay as they are. Those
        in the Bin have no folder to go back to, so they would go to the top level."""
        self.db.execute("UPDATE bin_items SET old_path = '{}' WHERE old_project_id = %s;", (project_id,))
        return self.db.execute(
            """DELETE FROM folders WHERE id = %s
               AND id IN (SELECT folder_id FROM projects) RETURNING id;""",
            (project_id,)).fetchone() is not None

    def holds(self, folder_id: UUID | None) -> bool:
        """Whether this folder is a project, inside one, or a folder for projects."""
        return self.db.execute(
            "SELECT 1 FROM folders WHERE id = %s AND (project_id IS NOT NULL OR id = %s OR holds_projects);",
            (folder_id, PROJECTS_ID)
        ).fetchone() is not None
