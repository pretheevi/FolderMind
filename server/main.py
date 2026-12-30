import os
import threading
from contextlib import asynccontextmanager
from typing import Optional
from uuid import UUID
from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from db.database import DB, get_db
from db.file_folder_query import FileFolderHandler
from db.migrate import migrate
from project import media, watcher
from search import map_builder
from search.reranker import reranker
from routes import bin, files, folders, preview, projects, search, test_runs, file_map

@asynccontextmanager
async def lifespan(app: FastAPI):
    migrate()
    # in the background, so the server answers while the model loads
    threading.Thread(target=reranker.warm_up, daemon=True).start()
    watcher.start()
    media.start()
    map_builder.start()
    yield
    watcher.stop()
    media.stop()
    map_builder.stop()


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
            allow_origins=["http://localhost:5174"],  # the app in client/
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

        # The server can read folders on this computer, so a website must not reach it
        # by pointing its own name at this address
        self.app.add_middleware(
            TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    def register_routes(self):
        # 1. List folders & files inside a folder (or root if folder_id is omitted)
        @self.api.get("/items")
        def list_items(folder_id: Optional[UUID] = None, db: DB = Depends(get_db)):
            return FileFolderHandler(db).list_items(folder_id)

        # 2. File routes
        self.api.include_router(prefix="/files", router=files.router)
        self.api.include_router(prefix="/files", router=preview.router)

        # 3. Folder routes
        self.api.include_router(prefix="/folders", router=folders.router)

        # 4. Deleted files and folders
        self.api.include_router(prefix="/bin", router=bin.router)

        # 5. Project folders on this computer
        self.api.include_router(prefix="/projects", router=projects.router)

        # 6. Running test cases from Excel files
        self.api.include_router(prefix="/test-runs", router=test_runs.router)

        # 7. Files placed by meaning
        self.api.include_router(prefix="/file-map", router=file_map.router)

        # 8. Search, used by AI assistants
        self.api.include_router(search.router)

        self.app.include_router(self.api)


server = InitializeServerAndDatabase()
server.register_middleware()
server.register_routes()
app = server.app
