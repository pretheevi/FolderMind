"""Keeps every project up to date while the server runs, in one background thread."""
import logging
import threading
from pathlib import Path

from watchfiles import watch

from project.disk import SKIP_DIRS
from project.sync import sync
from search import rag

logger = logging.getLogger("uvicorn.error")

QUIET_MS = 1500  # wait until nothing was saved for this long
LONGEST_WAIT_MS = 10_000
CHECK_EVERY_MS = 30_000  # also without a notice, in case one was missed

_wake = threading.Event()
_stopped = threading.Event()


def check_now() -> None:
    """Look at the projects again: one was added or removed, or the user asked."""
    _wake.set()


def start() -> None:
    _stopped.clear()
    threading.Thread(target=_run, name="projects", daemon=True).start()


def stop() -> None:
    _stopped.set()
    _wake.set()


def _roots() -> dict:
    with rag.db_session() as cur:
        return {row["folder_id"]: row["root"] for row in cur.execute(
            "SELECT folder_id, root FROM projects ORDER BY created_at;").fetchall()}


def sync_all() -> bool:
    changed = False
    for project_id in _roots():
        if _stopped.is_set():
            break
        try:
            changed |= sync(project_id)
        except Exception:  # one bad project must not stop the others
            logger.exception("Project %s: update failed", project_id)
    return changed


def _run() -> None:
    while not _stopped.is_set():
        _wake.clear()
        try:
            for _ in range(3):  # again, for what was saved during the first round
                if not sync_all():
                    break
            _wait()
        except Exception:
            logger.exception("Watching the projects failed; trying again")
            _wake.wait(10)


def _wait() -> None:
    """Until a project folder changes, someone calls check_now, or it is time."""
    roots = [root for root in _roots().values() if Path(root).is_dir()]
    if not roots:
        _wake.wait(CHECK_EVERY_MS / 1000)
        return
    for _ in watch(*roots, stop_event=_wake, debounce=LONGEST_WAIT_MS, step=QUIET_MS,
                   rust_timeout=CHECK_EVERY_MS, yield_on_timeout=True, raise_interrupt=False,
                   watch_filter=lambda _, path: SKIP_DIRS.isdisjoint(Path(path).parts)):
        return
