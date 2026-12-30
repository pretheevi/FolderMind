import shutil
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import DictRow

from db import spaces
from db.bin import BIN_ID
from db.projects import PROJECTS_ID


class FileFolderHandler:
    def __init__(self, db: psycopg.Cursor[DictRow]):
        self.db = db

    def create_folder(self, name: str, parent_id: UUID | None) -> DictRow | None:
        return self.db.execute(
            """
            INSERT INTO folders (name, parent_id)
            VALUES (%s, %s)
            RETURNING id, name, parent_id, created_at;
            """,
            (name, parent_id),
        ).fetchone()

    def list_items(self, folder_id: UUID | None) -> dict[str, list[DictRow]]:
        folders = self.db.execute(
            f"""SELECT * FROM folders
               WHERE parent_id IS NOT DISTINCT FROM %s AND id <> %s AND {spaces.top_level()}
               ORDER BY id <> %s, owner_id IS NULL, id <> %s, name;""",  # the fixed folders first
            (folder_id, BIN_ID, spaces.SHARED_ID, PROJECTS_ID),
        ).fetchall()
        files = self.db.execute(
            "SELECT * FROM files WHERE folder_id IS NOT DISTINCT FROM %s ORDER BY display_name;",
            (folder_id,),
        ).fetchall()
        return {"folders": folders, "files": files}

    def create_file(
        self,
        file_id: UUID,
        name: str,
        folder_id: UUID | None,
        disk_path: str,
        file_type: str | None,
        size_bytes: int,
    ) -> DictRow | None:
        return self.db.execute(
            """
            INSERT INTO files (id, display_name, folder_id, disk_path, file_type, size_bytes)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING *;
            """,
            (file_id, name, folder_id, disk_path, file_type, size_bytes),
        ).fetchone()

    def get_file(self, file_id: UUID) -> DictRow | None:
        """None also for another user's file."""
        file = self.db.execute(
            "SELECT * FROM files WHERE id = %s;",
            (file_id,),
        ).fetchone()
        return file if file and spaces.may_see(spaces.owner_of_file(self.db, file)) else None

    def rename_folder(self, folder_id: UUID, name: str) -> DictRow | None:
        return self.db.execute(
            "UPDATE folders SET name = %s WHERE id = %s RETURNING *;",
            (name, folder_id),
        ).fetchone()

    def rename_file(self, file_id: UUID, name: str) -> DictRow | None:
        return self.db.execute(
            "UPDATE files SET display_name = %s WHERE id = %s RETURNING *;",
            (name, file_id),
        ).fetchone()

    def move_folder(
        self,
        folder_id: UUID,
        target_folder_id: UUID | None,
    ) -> DictRow | None:
        return self.db.execute(
            "UPDATE folders SET parent_id = %s WHERE id = %s RETURNING *;",
            (target_folder_id, folder_id),
        ).fetchone()

    def move_file(
        self,
        file_id: UUID,
        target_folder_id: UUID | None,
    ) -> DictRow | None:
        return self.db.execute(
            "UPDATE files SET folder_id = %s WHERE id = %s RETURNING *;",
            (target_folder_id, file_id),
        ).fetchone()

    def copy_file(
        self,
        new_file_id: UUID,
        original: DictRow,
        target_folder_id: UUID | None,
        disk_path: str,
    ) -> DictRow | None:
        new_file = self.create_file(
            new_file_id,
            f"Copy of {original['display_name']}",
            target_folder_id,
            disk_path,
            original["file_type"],
            original["size_bytes"],
        )
        ids = {"new": new_file_id, "old": original["id"]}
        self.db.execute(
            """
            INSERT INTO sheets (file_id, name, position, hidden, header_rows, columns)
            SELECT %(new)s, name, position, hidden, header_rows, columns
            FROM sheets WHERE file_id = %(old)s;
            """,
            ids,
        )
        self.db.execute(
            """
            INSERT INTO sheet_rows (sheet_id, row_number, data)
            SELECT n.id, r.row_number, r.data
            FROM sheet_rows r
            JOIN sheets o ON o.id = r.sheet_id AND o.file_id = %(old)s
            JOIN sheets n ON n.position = o.position AND n.file_id = %(new)s;
            """,
            ids,
        )
        # each copied chunk points at the copy of its row
        self.db.execute(
            """
            INSERT INTO document_chunks
                (file_id, chunk_index, chunk_text, embedding, row_id, page_number, picture_id, start_seconds)
            SELECT %(new)s, c.chunk_index, c.chunk_text, c.embedding, nr.id, c.page_number, c.picture_id,
                   c.start_seconds
            FROM document_chunks c
            LEFT JOIN sheet_rows r ON r.id = c.row_id
            LEFT JOIN sheets o ON o.id = r.sheet_id
            LEFT JOIN sheets n ON n.file_id = %(new)s AND n.position = o.position
            LEFT JOIN sheet_rows nr ON nr.sheet_id = n.id AND nr.row_number = r.row_number
            WHERE c.file_id = %(old)s;
            """,
            ids,
        )
        self._copy_pictures(ids)
        self.db.execute(
            """
            INSERT INTO transcript_lines (file_id, position, start_seconds, end_seconds, text)
            SELECT %(new)s, position, start_seconds, end_seconds, text
            FROM transcript_lines WHERE file_id = %(old)s;
            """,
            ids,
        )
        # a copy has chunks only if the original had finished indexing
        status = original.get("index_status")
        status = status if status in ("ready", "skipped") else "failed"
        return self.db.execute(
            "UPDATE files SET index_status = %s WHERE id = %s RETURNING *;",
            (status, new_file_id),
        ).fetchone()

    def _copy_pictures(self, ids: dict) -> None:
        """A copy has its own pictures on disk, because deleting a file deletes them."""
        for picture in self.db.execute(
                "SELECT id, disk_path FROM pictures WHERE file_id = %(old)s;", ids).fetchall():
            new_id, disk_path = uuid4(), None
            if picture["disk_path"]:
                disk_path = str(Path(picture["disk_path"]).with_stem(str(new_id)).as_posix())
                if Path(picture["disk_path"]).exists():
                    shutil.copy2(picture["disk_path"], disk_path)
            both = {**ids, "picture": picture["id"], "copy": new_id, "disk_path": disk_path}
            self.db.execute(
                """
                INSERT INTO pictures (id, file_id, page_number, section_number, heading, sheet_name, row_number, start_seconds,
                                      disk_path, embedding, width, height, words)
                SELECT %(copy)s, %(new)s, page_number, section_number, heading, sheet_name, row_number, start_seconds,
                       %(disk_path)s, embedding, width, height, words
                FROM pictures WHERE id = %(picture)s;
                """, both)
            self.db.execute(
                "UPDATE document_chunks SET picture_id = %(copy)s "
                "WHERE file_id = %(new)s AND picture_id = %(picture)s;", both)

    def files_with_paths(self, everyone: bool = False) -> list[DictRow]:
        """Every file that is not in the Bin and that the viewer may see, with the path
        of its folder. `everyone` is for the File Map, which is made for all users."""
        seen = "TRUE" if everyone else spaces.top_level()
        return self.db.execute(
            f"""
            WITH RECURSIVE tree AS (
                SELECT id, '/' || name AS path FROM folders WHERE parent_id IS NULL AND id <> %s AND {seen}
                UNION ALL
                SELECT f.id, t.path || '/' || f.name FROM folders f JOIN tree t ON f.parent_id = t.id
            )
            SELECT files.*, COALESCE(tree.path, '/') AS folder_path
            FROM files LEFT JOIN tree ON tree.id = files.folder_id
            WHERE files.folder_id IS NULL OR tree.id IS NOT NULL
            ORDER BY files.display_name, folder_path;
            """,
            (BIN_ID,),
        ).fetchall()

    def folder_contents(self, folder_id: UUID) -> list[DictRow]:
        """Everything inside a folder: each folder as `parts`, each file with its
        `disk_path` too. `parts` are the names below the folder, and folders come first."""
        return self.db.execute(
            """
            WITH RECURSIVE inside AS (
                SELECT id, ARRAY[]::text[] AS parts FROM folders WHERE id = %s
                UNION ALL
                SELECT f.id, i.parts || f.name::text
                FROM folders f JOIN inside i ON f.parent_id = i.id
            )
            SELECT parts, NULL AS disk_path FROM inside WHERE cardinality(parts) > 0
            UNION ALL
            SELECT i.parts || f.display_name::text, f.disk_path
            FROM files f JOIN inside i ON f.folder_id = i.id
            ORDER BY disk_path NULLS FIRST, parts;
            """,
            (folder_id,),
        ).fetchall()

    def get_folder(self, folder_id: UUID) -> DictRow | None:
        """None also for another user's folder."""
        folder = self.db.execute(
            "SELECT * FROM folders WHERE id = %s;",
            (folder_id,),
        ).fetchone()
        return folder if folder and spaces.may_see(spaces.owner_of_folder(self.db, folder_id)) else None
