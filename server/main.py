import os
from contextlib import asynccontextmanager
from typing import Optional
from uuid import UUID
from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from database import DB, get_db
from file_folder_query import FileFolderHandler
from migrate import migrate
from routes import chats, files, folders

@asynccontextmanager
async def lifespan(app: FastAPI):
    migrate()
    yield


class InitializeServerAndDatabase:
    def __init__(self):
        os.makedirs("storage", exist_ok=True)
        os.makedirs("temporary", exist_ok=True)
        self.app = FastAPI(title="FolderMind API", version="1.0.0", lifespan=lifespan)
        self.api = APIRouter(prefix="/api")

    def register_middleware(self):
        # Allow React frontend to access the API
        self.app.add_middleware(
            CORSMiddleware,
            allow_origins=["http://localhost:5173"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    def register_routes(self):
        # 1. List folders & files inside a folder (or root if folder_id is omitted)
        @self.api.get("/items")
        def list_items(folder_id: Optional[UUID] = None, db: DB = Depends(get_db)):
            return FileFolderHandler(db).list_items(folder_id)

        # 2. File routes
        self.api.include_router(prefix="/files", router=files.router)

        # 3. Folder routes
        self.api.include_router(prefix="/folders", router=folders.router)

        # 4. Chat routes
        chat_routes = chats.Chats()
        chat_routes.register_routes()
        self.api.include_router(chat_routes.router)

        self.app.include_router(self.api)


server = InitializeServerAndDatabase()
server.register_middleware()
server.register_routes()
app = server.app
