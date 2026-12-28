"""Projects: folders on this computer that are shown and searched where they are.

A project is a folder at the top level, and everything in it carries its project_id.
The files belong to the user, not to FolderMind: they are read, never changed. Only
the list of files and their chunks are in the database."""
from uuid import UUID

import psycopg
from psycopg.rows import DictRow

from db.bin import Bin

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

    def add(self, name: str, root: str) -> UUID:
        free = Bin(self.db).free_name("folder", name, None)
        project_id = self.db.execute(
            "INSERT INTO folders (name) VALUES (%s) RETURNING id;", (free,)).fetchone()["id"]
        self.db.execute("INSERT INTO projects (folder_id, root) VALUES (%s, %s);", (project_id, root))
        self.db.execute("UPDATE folders SET project_id = id WHERE id = %s;", (project_id,))
        return project_id

    def cut_outs(self, project_id: UUID) -> list[str]:
        """Pictures that FolderMind made from the project's files, in storage/."""
        return [row["disk_path"] for row in self.db.execute(
            """SELECT p.disk_path FROM pictures p JOIN files f ON f.id = p.file_id
               WHERE f.project_id = %s AND p.disk_path IS NOT NULL;""", (project_id,)).fetchall()]

    def forget(self, project_id: UUID) -> bool:
        """Removes a project from FolderMind. Its files on disk stay as they are."""
        return self.db.execute(
            """DELETE FROM folders WHERE id = %s
               AND id IN (SELECT folder_id FROM projects) RETURNING id;""",
            (project_id,)).fetchone() is not None

    def holds(self, folder_id: UUID | None) -> bool:
        """Whether this folder is a project, or inside one."""
        return self.db.execute(
            "SELECT 1 FROM folders WHERE id = %s AND project_id IS NOT NULL;", (folder_id,)
        ).fetchone() is not None
