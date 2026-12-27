from uuid import UUID

import psycopg
from psycopg.rows import DictRow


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
            "SELECT * FROM folders WHERE parent_id IS NOT DISTINCT FROM %s ORDER BY name;",
            (folder_id,),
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
        return self.db.execute(
            "SELECT * FROM files WHERE id = %s;",
            (file_id,),
        ).fetchone()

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
                (file_id, chunk_index, chunk_text, embedding, row_id, page_number)
            SELECT %(new)s, c.chunk_index, c.chunk_text, c.embedding, nr.id, c.page_number
            FROM document_chunks c
            LEFT JOIN sheet_rows r ON r.id = c.row_id
            LEFT JOIN sheets o ON o.id = r.sheet_id
            LEFT JOIN sheets n ON n.file_id = %(new)s AND n.position = o.position
            LEFT JOIN sheet_rows nr ON nr.sheet_id = n.id AND nr.row_number = r.row_number
            WHERE c.file_id = %(old)s;
            """,
            ids,
        )
        # a copy has chunks only if the original had finished indexing
        status = "ready" if original.get("index_status") == "ready" else "failed"
        return self.db.execute(
            "UPDATE files SET index_status = %s WHERE id = %s RETURNING *;",
            (status, new_file_id),
        ).fetchone()

    def get_folder_file_paths(self, folder_id: UUID) -> list[DictRow]:
        return self.db.execute(
            """
            WITH RECURSIVE subfolders AS (
                SELECT id FROM folders WHERE id = %s
                UNION ALL
                SELECT f.id FROM folders f INNER JOIN subfolders s ON f.parent_id = s.id
            )
            SELECT disk_path FROM files WHERE folder_id IN (SELECT id FROM subfolders);
            """,
            (folder_id,),
        ).fetchall()

    def delete_folder(self, folder_id: UUID) -> DictRow | None:
        return self.db.execute(
            "DELETE FROM folders WHERE id = %s RETURNING id;",
            (folder_id,),
        ).fetchone()

    def delete_file(self, file_id: UUID) -> DictRow | None:
        return self.db.execute(
            "DELETE FROM files WHERE id = %s RETURNING disk_path;",
            (file_id,),
        ).fetchone()