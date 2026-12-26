from typing import Optional
from pydantic import BaseModel
from uuid import UUID
from fastapi import Depends, APIRouter, HTTPException
from database import DB, get_db
from chat_history_query import ChatHistoryQuery
from rag import ask_question

#------------------------------------------------------------------------------
# Chat History Endpoints.
#------------------------------------------------------------------------------
class ChatCreate(BaseModel):
    title: str = "New Chat"
    folder_id: Optional[UUID] = None

class MessageSend(BaseModel):
    question: str
    folder_id: Optional[UUID] = None


class Chats:
    def __init__(self):
        self.router = APIRouter()

    def register_routes(self):
        # 1. List all past chats (for a chat history dropdown/sidebar)
        @self.router.get("/chats")
        def list_chats(db: DB = Depends(get_db)):
            return ChatHistoryQuery(db).list_chats()

        # 2. Load all messages for a specific chat
        @self.router.get("/chats/{chat_id}/messages")
        def get_chat_messages(chat_id: UUID, db: DB = Depends(get_db)):
            return ChatHistoryQuery(db).get_messages(chat_id)

        # 3. Send a message inside a chat (auto-creates chat if chat_id is None)
        @self.router.post("/chats/send")
        def send_chat_message(
            body: MessageSend,
            chat_id: Optional[UUID] = None,
            db: DB = Depends(get_db),
        ):
            chat_history = ChatHistoryQuery(db)
            active_chat_id = chat_id

            # Create a new chat thread on the first message
            if active_chat_id is None:
                title = body.question[:40] + ("..." if len(body.question) > 40 else "")
                active_chat_id = chat_history.create_chat(title, body.folder_id)
                if active_chat_id is None:
                    raise HTTPException(status_code=500, detail="Failed to create chat")

            # Save user message
            chat_history.add_user_message(active_chat_id, body.question)

            # Run RAG search + Gemini answer
            rag_result = ask_question(body.question, body.folder_id)

            # Save assistant reply + cited source files
            ai_msg = chat_history.add_assistant_message(
                active_chat_id,
                rag_result["answer"],
                rag_result["sources"],
            )

            return {"chat_id": active_chat_id, "message": ai_msg}


        @self.router.delete("/chats/{chat_id}")
        def delete_chat(chat_id: UUID, db: DB = Depends(get_db)):
            ChatHistoryQuery(db).delete_chat(chat_id)
            return {"status": "deleted"}
