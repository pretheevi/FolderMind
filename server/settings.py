"""What differs between your own computer and a server that others reach. Set these in
the environment or in .env; with none set, FolderMind is for this computer only."""
import os

from dotenv import load_dotenv

load_dotenv()


def _list(name: str) -> list[str]:
    return [part.strip() for part in os.getenv(name, "").split(",") if part.strip()]


def _on(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes")


# the names the server is reached by, such as files.example.com
HOSTS = _list("FOLDERMIND_HOSTS")
PUBLIC = bool(HOSTS)
# typed when the first account is made, so that a stranger cannot make it first
SETUP_KEY = os.getenv("FOLDERMIND_SETUP_KEY", "")
# add a project by its path on the server; anyone who can reads that computer's folders
LOCAL_PROJECTS = _on("FOLDERMIND_LOCAL_PROJECTS")
