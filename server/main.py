import os
from pathlib import Path
import threading
from contextlib import asynccontextmanager
from typing import Optional
from uuid import UUID
from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
import settings
from db import spaces
from db.database import DB, get_db
from db.file_folder_query import FileFolderHandler
from db.migrate import migrate
from project import media, watcher
from search import map_builder
from search.reranker import reranker
from routes import auth, bin, files, folders, preview, projects, search, test_runs, file_map, uploads
from routes.access import as_viewer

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


WEB = Path(__file__).resolve().parents[1] / "client" / "dist"  # the built app, see the Dockerfile


class InitializeServerAndDatabase:
    def __init__(self):
        os.makedirs("storage", exist_ok=True)
        os.makedirs("temporary", exist_ok=True)
        # the list of endpoints is not shown to the world
        self.app = FastAPI(title="FolderMind API", version="1.0.0", lifespan=lifespan,
                           **({"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.PUBLIC else {}))
        self.api = APIRouter(prefix="/api")

    def register_middleware(self):
        @self.app.middleware("http")
        async def safe_headers(request, call_next):
            response = await call_next(request)
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Referrer-Policy"] = "no-referrer"
            if settings.PUBLIC:
                response.headers["Strict-Transport-Security"] = "max-age=31536000"
            return response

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
            TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver", *settings.HOSTS])

    def register_routes(self):
        # logging in, the only part that is open to anyone
        self.api.include_router(prefix="/auth", router=auth.router)
        # everything else asks who it is
        private = APIRouter(dependencies=[Depends(as_viewer)])

        # 1. List folders & files inside a folder (or root if folder_id is omitted)
        @private.get("/items")
        def list_items(folder_id: Optional[UUID] = None, db: DB = Depends(get_db)):
            if folder_id and not spaces.may_see(spaces.owner_of_folder(db, folder_id)):
                raise HTTPException(status_code=404, detail="Folder not found")
            if not folder_id and spaces.viewer_id() and spaces.exist(db):
                spaces.home(db, spaces.viewer_id())
            return FileFolderHandler(db).list_items(folder_id)

        # 2. File routes
        private.include_router(prefix="/files", router=files.router)
        private.include_router(prefix="/files", router=preview.router)

        # 3. Folder routes
        private.include_router(prefix="/folders", router=folders.router)

        # 4. Deleted files and folders
        private.include_router(prefix="/bin", router=bin.router)

        # 5. Project folders on this computer
        private.include_router(prefix="/projects/uploads", router=uploads.router)
        private.include_router(prefix="/projects", router=projects.router)

        # 6. Running test cases from Excel files
        private.include_router(prefix="/test-runs", router=test_runs.router)

        # 7. Files placed by meaning
        private.include_router(prefix="/file-map", router=file_map.router)

        # 8. Search, used by AI assistants
        private.include_router(search.router)
        self.api.include_router(private)

        self.app.include_router(self.api)
        if settings.PUBLIC and WEB.is_dir():  # after the API, which keeps /api; in development Vite serves it
            self.app.mount("/", StaticFiles(directory=WEB, html=True), name="web")


server = InitializeServerAndDatabase()
server.register_middleware()
server.register_routes()
app = server.app
