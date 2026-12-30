"""The Bin: a folder that is never listed, where deleted files and folders wait.

A deleted item is moved into it, and bin_items remembers where it was. What is
inside a deleted folder stays inside it, so only the folder itself is an item.
"""
import os
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.rows import DictRow

BIN_ID = UUID("00000000-0000-0000-0000-000000000b17")

ITEMS_SQL = """
    SELECT COALESCE(b.file_id, b.folder_id) AS id,
           CASE WHEN b.file_id IS NULL THEN 'folder' ELSE 'file' END AS type,
           COALESCE(f.display_name, d.name) AS name,
           b.old_path, b.old_parent_id, b.old_project_id, b.deleted_at, b.owner_id, f.size_bytes
    FROM bin_items b
    LEFT JOIN files f ON f.id = b.file_id
    LEFT JOIN folders d ON d.id = b.folder_id
"""


class Bin:
    def __init__(self, db: psycopg.Cursor[DictRow]):
        self.db = db

    def holds(self, folder_id: UUID | None) -> bool:
        """Whether this folder is the Bin, or anywhere inside it."""
        return self.db.execute(
            """
            WITH RECURSIVE up AS (
                SELECT id, parent_id FROM folders WHERE id = %s
                UNION
                SELECT p.id, p.parent_id FROM folders p JOIN up ON p.id = up.parent_id
            )
            SELECT 1 FROM up WHERE id = %s;
            """,
            (folder_id, BIN_ID),
        ).fetchone() is not None

    def items(self) -> list[DictRow]:
        """What the viewer may see: shared items and their own."""
        from db import spaces
        return self.db.execute(
            f"{ITEMS_SQL} WHERE b.owner_id IS NULL OR b.owner_id = {spaces.mine()} "
            "ORDER BY b.deleted_at DESC, name;").fetchall()

    def take(self, item_id: UUID) -> DictRow | None:
        """One item, locked so it cannot be restored and deleted at the same time."""
        from db import spaces
        return self.db.execute(
            f"{ITEMS_SQL} WHERE (b.file_id = %(id)s OR b.folder_id = %(id)s) "
            f"AND (b.owner_id IS NULL OR b.owner_id = {spaces.mine()}) FOR UPDATE OF b;",
            {"id": item_id},
        ).fetchone()

    def put_file(self, file: DictRow, project_id: UUID | None = None) -> None:
        self._remember("file_id", file["id"], file["folder_id"], project_id)
        self.db.execute("UPDATE files SET folder_id = %s WHERE id = %s;", (BIN_ID, file["id"]))

    def put_folder(self, folder: DictRow) -> None:
        self._remember("folder_id", folder["id"], folder["parent_id"])
        self.db.execute("UPDATE folders SET parent_id = %s WHERE id = %s;", (BIN_ID, folder["id"]))

    def _remember(self, column: str, item_id: UUID, parent_id: UUID | None,
                  project_id: UUID | None = None) -> None:
        names = self.db.execute(
            """
            WITH RECURSIVE up AS (
                SELECT name, parent_id, 0 AS depth FROM folders WHERE id = %s
                UNION ALL
                SELECT p.name, p.parent_id, up.depth + 1
                FROM folders p JOIN up ON p.id = up.parent_id
            )
            SELECT name FROM up ORDER BY depth DESC;
            """,
            (parent_id,),
        ).fetchall()
        from db import spaces
        self.db.execute(
            f"""INSERT INTO bin_items ({column}, old_parent_id, old_project_id, old_path, owner_id)
                VALUES (%s, %s, %s, %s, %s);""",
            (item_id, parent_id, project_id, [row["name"] for row in names],
             spaces.owner_of_folder(self.db, parent_id)),
        )

    def forget(self, item_id: UUID) -> None:
        """It is not in the Bin any more."""
        self.db.execute("DELETE FROM bin_items WHERE file_id = %(id)s OR folder_id = %(id)s;", {"id": item_id})

    def restore(self, item_id: UUID) -> dict | None:
        """Put an item back where it was. If its folder is gone or in the Bin,
        folders with the same names are used, or made. For one that was in a project,
        see project/files.py."""
        item = self.take(item_id)
        if not item:
            return None
        parent_id = item["old_parent_id"]
        if item["old_path"] and (parent_id is None or self.holds(parent_id)):
            parent_id = self._folder_at(item["old_path"], item["owner_id"])
        from db import spaces
        if parent_id is None and spaces.exist(self.db):  # such as after its project was removed
            parent_id = spaces.home(self.db, item["owner_id"]) if item["owner_id"] else spaces.SHARED_ID

        name = self.free_name(item["type"], item["name"], parent_id)
        if item["type"] == "file":
            self.db.execute("UPDATE files SET folder_id = %s, display_name = %s WHERE id = %s;",
                            (parent_id, name, item_id))
        else:
            self.db.execute("UPDATE folders SET parent_id = %s, name = %s WHERE id = %s;",
                            (parent_id, name, item_id))
        self.forget(item_id)
        return {"id": item_id, "type": item["type"], "name": name, "folder_id": parent_id}

    def _folder_at(self, names: list[str], owner_id: UUID | None) -> UUID | None:
        folder_id = None
        if owner_id:  # the first name is that user's own space
            from db import spaces
            folder_id, names = spaces.home(self.db, owner_id), names[1:]
        for name in names:
            row = self.db.execute(
                """SELECT id FROM folders
                   WHERE name = %s AND parent_id IS NOT DISTINCT FROM %s AND id <> %s
                     AND project_id IS NULL AND owner_id IS NULL
                   ORDER BY created_at LIMIT 1;""",
                (name, folder_id, BIN_ID),
            ).fetchone() or self.db.execute(
                "INSERT INTO folders (name, parent_id) VALUES (%s, %s) RETURNING id;",
                (name, folder_id),
            ).fetchone()
            folder_id = row["id"]
        return folder_id

    def free_name(self, kind: str, name: str, parent_id: UUID | None) -> str:
        """`name`, or "name (2)" when something else took it in the meantime."""
        table, column, parent = (("files", "display_name", "folder_id") if kind == "file"
                                 else ("folders", "name", "parent_id"))
        taken = {row["name"] for row in self.db.execute(
            f"""SELECT {column} AS name FROM {table}
                WHERE {parent} IS NOT DISTINCT FROM %s AND id <> %s;""",
            (parent_id, BIN_ID),
        ).fetchall()}
        stem, extension = os.path.splitext(name) if kind == "file" else (name, "")
        free, number = name, 2
        while free in taken:
            free, number = f"{stem} ({number}){extension}", number + 1
        return free

    def delete(self, item_id: UUID) -> list[str] | None:
        """Delete an item for good. Returns the names of files that could not be
        deleted, such as one open in another program; those stay in the Bin."""
        item = self.take(item_id)
        if not item:
            return None
        files = self.db.execute(
            """
            WITH RECURSIVE inside AS (
                SELECT id FROM folders WHERE id = %(id)s
                UNION
                SELECT f.id FROM folders f JOIN inside i ON f.parent_id = i.id
            )
            SELECT id, display_name, disk_path,
                   ARRAY(SELECT p.disk_path FROM pictures p
                         WHERE p.file_id = files.id AND p.disk_path IS NOT NULL) AS pictures
            FROM files
            WHERE (id = %(id)s OR folder_id IN (SELECT id FROM inside))
              AND project_id IS NULL;  -- a project's files are the user's own
            """,
            {"id": item_id},
        ).fetchall()
        kept = []
        for file in files:
            try:
                for path in [file["disk_path"], *file["pictures"]]:
                    Path(path).unlink(missing_ok=True)
            except OSError:
                kept.append(file["display_name"])
            else:
                self.db.execute("DELETE FROM files WHERE id = %s;", (file["id"],))
        if not kept:
            self.db.execute("DELETE FROM folders WHERE id = %s;", (item_id,))
        return kept
