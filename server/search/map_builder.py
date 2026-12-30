"""Makes the File Map again when files have changed, in its own thread.

The map is saved in the database, so it is there at once after a restart. It takes
tens of seconds for a thousand files, so while files are still being indexed it
waits until they have stopped changing."""
import hashlib
import logging
import threading

import numpy as np
from psycopg.types.json import Jsonb

from db.file_folder_query import FileFolderHandler
from db.spaces import owner_of_folder
from search import rag
from search.file_map import layout, nearest

logger = logging.getLogger("uvicorn.error")

CHECK_EVERY = 15  # seconds
METHOD = "2"  # change it when the layout changes, so that saved maps are made again

_stopped = threading.Event()


def start() -> None:
    _stopped.clear()
    threading.Thread(target=_run, name="file map", daemon=True).start()


def stop() -> None:
    _stopped.set()


def current(cur) -> tuple[str, list[dict], int]:
    """What the map should be made of now: a fingerprint, the files that have indexed
    text, and how many have none. Renaming or moving a file does not change it."""
    indexed = {r["file_id"]: r for r in cur.execute(
        """SELECT file_id, count(*) AS chunks, max(created_at) AS newest
           FROM document_chunks WHERE embedding IS NOT NULL GROUP BY file_id;""").fetchall()}
    listed = FileFolderHandler(cur).files_with_paths(everyone=True)
    files = sorted(({**f, "chunks": indexed[f["id"]]["chunks"]} for f in listed if f["id"] in indexed),
                   key=lambda f: str(f["id"]))
    made_of = hashlib.sha256(METHOD.encode())
    for f in files:
        made_of.update(f"{f['id']} {f['chunks']} {indexed[f['id']]['newest']}\n".encode())
    return made_of.hexdigest(), files, len(listed) - len(files)


def saved(cur) -> dict | None:
    return cur.execute("SELECT made_of, points FROM file_map;").fetchone()


def place(vectors: np.ndarray, owners: list) -> list[tuple]:
    """(x, y, closest) for each vector. The shared files are laid out among themselves
    and know nothing of anyone's own. A user's own file goes near the files like it,
    and its closest are among the shared and that user's own."""
    shared = [i for i, owner in enumerate(owners) if owner is None]
    if len(shared) < 4:  # too few to draw around; private files are still not listed for others
        placed = dict(enumerate(layout(vectors)))
    else:
        placed = dict(zip(shared, layout(vectors[shared])))
    found = {}
    for owner in dict.fromkeys([None, *owners]):
        group = [i for i, o in enumerate(owners) if o is None or o == owner]
        for i, near in zip(group, nearest(vectors[group])):
            if owners[i] == owner:
                found[i] = [(group[j], score) for j, score in near]
    for i, owner in enumerate(owners):
        if i not in placed:
            beside = [(j, score) for j, score in found[i] if owners[j] is None] or [(shared[0], 1.0)]
            weight = sum(max(score, 0.01) for _, score in beside)
            point = sum(placed[j] * max(score, 0.01) for j, score in beside) / weight
            turn = 2.4 * i  # so that files with the same neighbours do not cover each other
            placed[i] = np.clip(point + 0.008 * np.array([np.cos(turn), np.sin(turn)]), 0, 1)
    return [(*placed[i], found[i]) for i in range(len(owners))]


def build() -> None:
    """Make and save the map of the files as they are now."""
    with rag.db_session() as cur:
        made_of, files, _ = current(cur)
        means = {r["file_id"]: r["embedding"] for r in cur.execute(
            """SELECT file_id, avg(embedding) AS embedding
               FROM document_chunks WHERE embedding IS NOT NULL GROUP BY file_id;""").fetchall()}
        owner_of = {folder: owner_of_folder(cur, folder) for folder in {f["folder_id"] for f in files}}
    # no connection is held while the map is computed
    files = [f for f in files if f["id"] in means]
    points = {}
    if files:
        vectors = np.array([means[f["id"]].to_numpy() for f in files], dtype=np.float32)
        for f, (x, y, near) in zip(files, place(vectors, [owner_of[f["folder_id"]] for f in files])):
            points[str(f["id"])] = {
                "x": round(float(x), 4), "y": round(float(y), 4),
                "near": [{"id": str(files[j]["id"]), "score": round(score, 3)} for j, score in near]}
    with rag.db_session() as cur:
        cur.execute(
            """INSERT INTO file_map (id, made_of, points) VALUES (1, %s, %s)
               ON CONFLICT (id) DO UPDATE SET made_of = EXCLUDED.made_of, points = EXCLUDED.points,
                                              made_at = now();""",
            (made_of, Jsonb(points)))


def _run() -> None:
    before = None
    while not _stopped.is_set():
        try:
            with rag.db_session() as cur:
                now = current(cur)[0]
                old = saved(cur)
            # the first map at once; later ones when two looks in a row saw the same files
            if not old or (old["made_of"] != now and now == before):
                build()
            before = now
        except Exception:
            logger.exception("Making the File Map failed; trying again")
        _stopped.wait(CHECK_EVERY)
