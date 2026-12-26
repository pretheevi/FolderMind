from uuid import UUID

import psycopg
from psycopg.rows import DictRow


class ChatHistoryQuery:
    def __init__(self, db: psycopg.Cursor[DictRow]):
        self.db = db

    def list_chats(self) -> list[DictRow]:
        return self.db.execute(
            "SELECT * FROM chats ORDER BY created_at DESC;"
        ).fetchall()

    def get_messages(self, chat_id: UUID) -> list[DictRow]:
        return self.db.execute(
            "SELECT * FROM messages WHERE chat_id = %s ORDER BY created_at ASC;",
            (chat_id,),
        ).fetchall()

    def create_chat(
        self,
        title: str,
        folder_id: UUID | None,
    ) -> UUID | None:
        row = self.db.execute(
            "INSERT INTO chats (title, folder_id) VALUES (%s, %s) RETURNING id;",
            (title, folder_id),
        ).fetchone()
        return row["id"] if row else None

    def add_user_message(self, chat_id: UUID, content: str) -> None:
        self.db.execute(
            "INSERT INTO messages (chat_id, role, content) VALUES (%s, 'user', %s);",
            (chat_id, content),
        )

    def add_assistant_message(
        self,
        chat_id: UUID,
        content: str,
        sources: list[str],
    ) -> DictRow | None:
        return self.db.execute(
            """
            INSERT INTO messages (chat_id, role, content, sources)
            VALUES (%s, 'assistant', %s, %s)
            RETURNING *;
            """,
            (chat_id, content, sources),
        ).fetchone()

    def delete_chat(self, chat_id: UUID) -> None:
        self.db.execute("DELETE FROM chats WHERE id = %s;", (chat_id,))