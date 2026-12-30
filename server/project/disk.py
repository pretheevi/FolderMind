"""What is in a project folder: which files to list, and which of those to search."""
import fnmatch
import os
import stat
import subprocess
import threading
from pathlib import Path

from document.audio import AUDIO_TYPES
from document.picture import PICTURE_TYPES
from document.video import VIDEO_TYPES

# Where projects added in the app are kept. FolderMind's own Git ignores it, so each
# project has its own version control.
PROJECTS_DIR = Path(__file__).resolve().parents[2] / "projects"
# Held while files are moved in the app, and while sync.py compares a folder with the
# database, so that neither sees half of the other's work.
CHANGING = threading.Lock()

MAX_FILES = 5000
MAX_TEXT_BYTES = 500_000
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024  # as for uploads
BINARY_DOCUMENTS = {".pdf", ".docx", ".xlsx"}
# the largest picture, recording or video that is read, by its type
MEDIA_BYTES = {
    **dict.fromkeys(PICTURE_TYPES, 20 * 1024 * 1024),
    **dict.fromkeys(AUDIO_TYPES, 100 * 1024 * 1024),
    **dict.fromkeys(VIDEO_TYPES, 500 * 1024 * 1024),
}
MAX_READ_BYTES = max(MEDIA_BYTES.values())  # larger files are only listed

# never listed, also when Git tracks them
SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__"}
# not listed when there is no .gitignore to ask
BUILD_DIRS = {"dist", "build", "out", "target", "coverage", ".next", ".nuxt", ".gradle",
              ".idea", ".vs", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache"}
# never listed, stored or searched, because they hold passwords and keys
SECRET_FILES = (".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks",
                "*.keystore", "*.kdbx", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
                ".npmrc", ".pypirc", ".netrc", "_netrc", ".git-credentials", ".pgpass",
                "credentials", "credentials.json", "secrets.*", "service-account*.json",
                "*.tfvars", "*.tfstate", "*.tfstate.*")
EXAMPLE_FILES = (".env.example", ".env.sample", ".env.template")
# listed, but not worth searching
GENERATED_FILES = ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
                   "bun.lock", "poetry.lock", "uv.lock", "pipfile.lock", "cargo.lock",
                   "composer.lock", "gemfile.lock", "go.sum", "*.min.js", "*.min.css",
                   "*.map", "*.svg", "*.log")


def _matches(name: str, patterns: tuple) -> bool:
    return any(fnmatch.fnmatchcase(name.lower(), pattern) for pattern in patterns)


def is_secret(name: str) -> bool:
    return _matches(name, SECRET_FILES) and not _matches(name, EXAMPLE_FILES)


def _git(root: Path, *arguments: str) -> bytes | None:
    """What Git answers, or None when it is not installed, says no or refuses."""
    # a cloned folder can name a program for Git to run here; that is switched off
    command = ["git", "-c", "core.fsmonitor=false", "-C", str(root), *arguments]
    try:
        return subprocess.run(command, capture_output=True, timeout=60, check=True,
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def _ignored(root: Path, name: str) -> bool:
    return _git(root, "check-ignore", "-q", "--", name) is not None


def _uses_git(root: Path) -> bool:
    """Whether .gitignore files apply to this folder. They do not when it is in someone
    else's repository that ignores all of it, as FolderMind's does with projects/."""
    if (root / ".git").exists():
        return True
    return any((folder / ".git").exists() for folder in root.parents) and not _ignored(root, ".")


def _from_git(root: Path) -> list[str] | None:
    """The files Git tracks or would track, so .gitignore is followed exactly. None
    when this is not a Git folder, or Git is not installed or refuses to read it."""
    if not _uses_git(root):
        return None
    reply = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return None if reply is None else [name for name in reply.decode("utf-8", "replace").split("\0") if name]


def is_listed(root: Path, name: str) -> bool:
    """Whether `list_files` would show a new file with this path inside the project."""
    return not is_secret(name.split("/")[-1]) and not (_uses_git(root) and _ignored(root, name))


def _from_folders(root: Path) -> list[str]:
    found = []
    for folder, folders, names in os.walk(root):
        folders[:] = [f for f in folders if f not in SKIP_DIRS and f not in BUILD_DIRS]
        found += [Path(folder, name).relative_to(root).as_posix() for name in names]
        if len(found) > MAX_FILES * 2:  # surely too many; stop looking
            break
    return found


def list_files(root: Path) -> dict[str, os.stat_result]:
    """Every file to show, by its path inside the project, such as "src/app.py".
    Links are left out, so nothing outside the folder is ever read."""
    names = _from_git(root)
    found = {}
    for name in _from_folders(root) if names is None else names:
        *folders, last = name.split("/")
        if is_secret(last) or not SKIP_DIRS.isdisjoint(folders):
            continue
        try:
            details = os.lstat(root / name)
        except OSError:  # deleted, but Git does not know yet
            continue
        if stat.S_ISREG(details.st_mode):
            found[name] = details
    if len(found) > MAX_FILES:
        raise ValueError(f"This folder has more than {MAX_FILES:,} files. Open a smaller one.")
    return found


def is_searchable(name: str, data: bytes) -> bool:
    """Whether the text of a file belongs in search. The rest is only listed."""
    if not data.strip() or _matches(name, GENERATED_FILES):
        return False
    if Path(name).suffix.lower() in BINARY_DOCUMENTS:
        return len(data) <= MAX_DOCUMENT_BYTES
    if len(data) > MAX_TEXT_BYTES or b"\0" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True
