"""Shared Space and each user's My Space: who may see and change what.

Everything under Shared Space is read by every user and changed by editors and admins.
My Space is a folder with an `owner_id`; only that user sees or changes anything in
it, admins included. What is at the top level without an owner counts as shared.

Queries ask for the `viewer`, which each request sets (routes/access.py). Without one,
such as in a script, only what is shared is seen and nothing is changed."""
from contextvars import ContextVar
from uuid import UUID

from db.bin import BIN_ID
from db.projects import PROJECTS_ID

SHARED_ID = UUID("00000000-0000-0000-0000-000000005a4e")
SHARED_NAME = "Shared Space"
HOME_NAME = "My Space"
CHANGES_SHARED = ("admin", "editor")

viewer: ContextVar[dict | None] = ContextVar("viewer", default=None)


def viewer_id() -> UUID | None:
    user = viewer.get()
    return user["id"] if user else None


def mine() -> str:
    """SQL for the viewer's id. A UUID cannot carry anything else into the query."""
    user_id = viewer_id()
    return f"'{UUID(str(user_id))}'::uuid" if user_id else "NULL::uuid"


def top_level() -> str:
    """SQL limiting folders to the ones the viewer may see at the top level."""
    return f"(owner_id IS NULL OR owner_id = {mine()})"


def visible_files() -> str:
    """SQL limiting files f to what the viewer may see, which leaves out the Bin."""
    return f"""
    AND (f.folder_id IS NULL OR f.folder_id IN (
        WITH RECURSIVE seen AS (
            SELECT id FROM folders WHERE parent_id IS NULL AND id <> '{BIN_ID}' AND {top_level()}
            UNION ALL
            SELECT c.id FROM folders c JOIN seen s ON c.parent_id = s.id
        )
        SELECT id FROM seen
    ))
    """


def owner_of_folder(db, folder_id: UUID | None) -> UUID | None:
    """Whose My Space the folder is in, also from the Bin. None for shared folders."""
    chain = db.execute(
        """
        WITH RECURSIVE up AS (
            SELECT id, parent_id, owner_id, 0 AS depth FROM folders WHERE id = %s
            UNION ALL
            SELECT p.id, p.parent_id, p.owner_id, up.depth + 1 FROM folders p JOIN up ON p.id = up.parent_id
        )
        SELECT id, owner_id FROM up ORDER BY depth;
        """, (folder_id,)).fetchall()
    if not chain:
        return None
    if chain[-1]["id"] != BIN_ID or len(chain) == 1:
        return chain[-1]["owner_id"]
    item = db.execute("SELECT owner_id FROM bin_items WHERE folder_id = %s;", (chain[-2]["id"],)).fetchone()
    return item["owner_id"] if item else None


def owner_of_file(db, file: dict) -> UUID | None:
    if file["folder_id"] == BIN_ID:
        item = db.execute("SELECT owner_id FROM bin_items WHERE file_id = %s;", (file["id"],)).fetchone()
        return item["owner_id"] if item else None
    return owner_of_folder(db, file["folder_id"])


def may_see(owner: UUID | None) -> bool:
    return owner is None or owner == viewer_id()


def may_change(owner: UUID | None) -> bool:
    if owner:
        return owner == viewer_id()
    user = viewer.get()
    return bool(user) and user["role"] in CHANGES_SHARED


def projects_of(db, user_id: UUID | None) -> UUID:
    """The fixed folder for projects: the shared one, or the one in a user's My Space."""
    if not user_id:
        return PROJECTS_ID
    parent = home(db, user_id)
    found = db.execute("SELECT id FROM folders WHERE parent_id = %s AND holds_projects;", (parent,)).fetchone()
    return (found or db.execute(
        "INSERT INTO folders (name, parent_id, holds_projects) VALUES ('Projects', %s, true) RETURNING id;",
        (parent,)).fetchone())["id"]


def exist(db) -> bool:
    return db.execute("SELECT 1 FROM folders WHERE id = %s;", (SHARED_ID,)).fetchone() is not None


def home(db, user_id: UUID) -> UUID:
    """The user's My Space, made if they have none yet."""
    db.execute("""INSERT INTO folders (name, owner_id) VALUES (%s, %s)
                  ON CONFLICT (owner_id) WHERE parent_id IS NULL DO NOTHING;""", (HOME_NAME, user_id))
    return db.execute("SELECT id FROM folders WHERE owner_id = %s AND parent_id IS NULL;",
                      (user_id,)).fetchone()["id"]


def adopt(db) -> None:
    """Make Shared Space and move everything at the top level into it, then give each
    user a My Space. It changes nothing when done again."""
    db.execute("INSERT INTO folders (id, name) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING;",
               (SHARED_ID, SHARED_NAME))
    db.execute("""UPDATE folders SET parent_id = %s
                  WHERE parent_id IS NULL AND owner_id IS NULL AND id <> ALL(%s);""",
               (SHARED_ID, [SHARED_ID, BIN_ID]))
    db.execute("UPDATE files SET folder_id = %s WHERE folder_id IS NULL;", (SHARED_ID,))
    db.execute("""UPDATE bin_items SET old_path = array_prepend(%s::text, old_path)
                  WHERE owner_id IS NULL AND old_path[1] IS DISTINCT FROM %s;""", (SHARED_NAME, SHARED_NAME))
    for user in db.execute("SELECT id FROM users;").fetchall():
        home(db, user["id"])
