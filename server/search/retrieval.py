"""Finds the chunks that best answer a question.

    question ─> vector search ──┐
             ─> keyword search ─┴> merge, drop duplicates ─> rerank ─> neighbours

The caller decides whether to search again. It can pass the ids it already has
in `exclude`, so each round returns something new. Nothing here calls a chat
model or writes an answer.

Pictures that look like the question are a separate list, because their scores
are on another scale than those of text.
"""
import logging
import re
from uuid import UUID

from document.audio import clock
from search.rag import file_scope, db_session, embed_texts
from db.bin import BIN_ID
from db.spaces import top_level
from search.reranker import RerankerUnavailable, reranker

logger = logging.getLogger("uvicorn.error")

TOP_K = 8   # best matches by meaning, always kept by the hybrid order
EXTRA = 2   # matches the keyword search may add to those
DEFAULT_LIMIT = TOP_K + EXTRA
DEFAULT_CANDIDATES = 25
MAX_CANDIDATES = 100  # each one costs reranking time

# Measured on ten drawn pictures: right ones mostly score 0.057 to 0.09, others up to 0.063
LEAST_ALIKE = 0.055
NEAR_BEST = 0.015  # others this close to the best picture are shown too
MAX_PICTURES = 4

FILE_PREFIX = re.compile(r"\AFile: [^\n]*\n\n")
HEADING = re.compile(r"#{1,6} (.+)")
SHEET_ROW = re.compile(r"\A## Sheet: ([^\n]+)\n## Row (\d+)")
# only these formats write headings as leading "#" lines; in a .txt file or a
# PDF such a line is just text
HEADING_TYPES = (".md", ".html", ".docx", ".json")

VECTOR_SQL = """
    SELECT dc.id, 1 - (dc.embedding <=> %(vector)s::vector) AS similarity
    FROM document_chunks dc
    JOIN files f ON dc.file_id = f.id
    WHERE dc.id <> ALL(%(exclude)s::uuid[]) {scope}
    ORDER BY dc.embedding <=> %(vector)s::vector
    LIMIT %(limit)s;
"""
# Keyword matches, where rare words (837, carequality) count more than common
# ones. Excluded chunks are dropped last, so they do not change those weights.
KEYWORD_SQL = """
    WITH terms AS (
        SELECT lexeme FROM unnest(to_tsvector('english', %(question)s))
    ),
    matches AS (
        SELECT dc.id, dc.chunk_index,
               count(*) OVER (PARTITION BY t.lexeme) AS found_in
        FROM terms t
        JOIN document_chunks dc
          ON to_tsvector('english', dc.chunk_text) @@ quote_literal(t.lexeme)::tsquery
        JOIN files f ON dc.file_id = f.id
        WHERE TRUE {scope}
    )
    SELECT id
    FROM matches, (SELECT count(*) AS total FROM document_chunks) AS everything
    WHERE id <> ALL(%(exclude)s::uuid[])
    GROUP BY id, chunk_index, total
    ORDER BY sum(ln(total::float / found_in)) DESC, chunk_index, id
    LIMIT %(limit)s;
"""
CHUNK_SQL = """
    SELECT dc.id, dc.file_id, dc.chunk_index, dc.chunk_text, dc.page_number, dc.picture_id,
           dc.start_seconds,
           f.display_name, f.disk_path, f.folder_id, f.project_id,
           s.name AS sheet_name, r.row_number
    FROM document_chunks dc
    JOIN files f ON f.id = dc.file_id
    LEFT JOIN sheet_rows r ON r.id = dc.row_id
    LEFT JOIN sheets s ON s.id = r.sheet_id
"""
PICTURE_SQL = """
    SELECT * FROM (
        SELECT p.id, p.file_id, p.page_number, p.heading, p.sheet_name, p.row_number, p.start_seconds,
               p.width, p.height, f.display_name, f.disk_path, f.folder_id, f.project_id,
               1 - (p.embedding <=> %(vector)s::vector) AS similarity,
               -- a video has many frames alike, so only its best one is shown
               row_number() OVER (
                   PARTITION BY p.file_id, CASE WHEN p.start_seconds IS NULL THEN p.id END
                   ORDER BY p.embedding <=> %(vector)s::vector) AS nth
        FROM pictures p
        JOIN files f ON p.file_id = f.id
        WHERE 1 - (p.embedding <=> %(vector)s::vector) >= %(least)s {scope}
    ) AS found
    WHERE nth = 1
    ORDER BY similarity DESC
    LIMIT %(limit)s;
"""
FOLDER_PATHS_SQL = """
    WITH RECURSIVE up AS (
        SELECT id AS leaf, name, parent_id, 0 AS depth FROM folders WHERE id = ANY(%s)
        UNION ALL
        SELECT up.leaf, p.name, p.parent_id, up.depth + 1
        FROM up JOIN folders p ON p.id = up.parent_id
    )
    SELECT leaf, '/' || string_agg(name, '/' ORDER BY depth DESC) AS path
    FROM up GROUP BY leaf;
"""


def folder_in_question(question: str, cur) -> UUID | None:
    """The folder of a path such as /Work/Projects written in the question."""
    match = re.search(r"(?:^|\s)(/[a-zA-Z0-9_\-./]+)", question)
    folder = None
    for name in (match.group(1).split("/") if match else []):
        if not name:
            continue
        row = cur.execute(
            "SELECT id FROM folders WHERE name = %s AND parent_id IS NOT DISTINCT FROM %s AND id <> %s "
            f"AND {top_level()};",
            (name, folder, BIN_ID),
        ).fetchone()
        if not row:
            return None
        folder = row["id"]
    return folder


def hybrid_order(by_meaning: list, by_keyword: list, size: int) -> list:
    """Merge two rankings of ids without repeats: the best by meaning, a few
    that only the keywords found, then the rest of both in turn."""
    head = by_meaning[:TOP_K]
    head += [i for i in by_keyword if i not in head][:EXTRA]
    rest = []
    for position in range(max(len(by_meaning), len(by_keyword))):
        rest += by_meaning[position:position + 1] + by_keyword[position:position + 1]
    return list(dict.fromkeys(head + rest))[:size]


def drop_repeated_text(candidates: list[dict]) -> list[dict]:
    """Keep the first of several chunks with the same text, as copied files
    have, and note the others on it."""
    kept = {}
    for chunk in candidates:
        text = " ".join(FILE_PREFIX.sub("", chunk["chunk_text"]).split())
        first = kept.setdefault(text, chunk)
        if first is chunk:
            chunk["duplicates"] = []
        else:
            first["duplicates"].append(chunk)
    return list(kept.values())


def find_candidates(cur, query: str, vector: list[float], folder: UUID | None,
                    exclude: list[UUID], size: int) -> tuple[list[dict], bool]:
    """Up to `size` chunks in hybrid order, and whether the scope holds more."""
    scope = file_scope(folder)
    params = {"folder": folder, "vector": vector, "question": query,
              "exclude": exclude, "limit": size + 1}  # one extra shows there are more
    # Compare every chunk instead of using the vector index, which is approximate:
    # on 7,000 chunks it missed the closest one for 6 of 15 questions, and saved
    # only 0.15 seconds. It also filters late, so small folders could come back short.
    cur.execute("SET LOCAL enable_indexscan = off;")
    by_meaning = cur.execute(VECTOR_SQL.format(scope=scope), params).fetchall()
    cur.execute("SET LOCAL enable_indexscan = on;")
    by_keyword = cur.execute(KEYWORD_SQL.format(scope=scope), params).fetchall()

    similarity = {row["id"]: row["similarity"] for row in by_meaning}
    keyword_ids = [row["id"] for row in by_keyword]
    everything = set(similarity) | set(keyword_ids)
    ids = hybrid_order(list(similarity), keyword_ids, size)

    chunks = {row["id"]: row for row in cur.execute(
        CHUNK_SQL + " WHERE dc.id = ANY(%s);", (ids,)).fetchall()}
    candidates = []
    for chunk_id in ids:
        if chunk_id not in chunks:  # its file was deleted a moment ago
            continue
        found_by = [name for name, found in
                    (("meaning", chunk_id in similarity), ("keywords", chunk_id in keyword_ids))
                    if found]
        candidates.append({**chunks[chunk_id], "similarity": similarity.get(chunk_id),
                           "found_by": found_by})
    return drop_repeated_text(candidates), len(everything) > len(ids)


def find_pictures(cur, vector: list[float], folder: UUID | None) -> list[dict]:
    """The pictures that look like the question, best first. Often there are none."""
    found = cur.execute(PICTURE_SQL.format(scope=file_scope(folder)), {
        "folder": folder, "vector": vector, "least": LEAST_ALIKE, "limit": MAX_PICTURES,
    }).fetchall()
    return [p for p in found if p["similarity"] >= found[0]["similarity"] - NEAR_BEST]


def rank(question: str, candidates: list[dict]) -> str:
    """Sort by the reranker's score. If it cannot be used, leave the hybrid
    order alone and return the reason."""
    for chunk in candidates:
        chunk["score"] = None
    try:
        scores = reranker.score(question, [chunk["chunk_text"] for chunk in candidates])
    except RerankerUnavailable as error:
        return str(error)
    for chunk, score in zip(candidates, scores):
        chunk["score"] = score
    candidates.sort(key=lambda chunk: -chunk["score"])  # ties keep the hybrid order
    return ""


def add_neighbours(cur, hits: list[dict], exclude: list[UUID]) -> list[dict]:
    """Each match with the chunks just before and after it, best match first.
    Chunks the caller already has are left out."""
    if not hits:
        return []
    nearby = cur.execute(
        CHUNK_SQL + """
        JOIN unnest(%s::uuid[], %s::int[]) AS hit(file_id, chunk_index)
          ON dc.file_id = hit.file_id
         AND dc.chunk_index BETWEEN hit.chunk_index - 1 AND hit.chunk_index + 1
        WHERE dc.id <> ALL(%s::uuid[]);
        """,
        ([hit["file_id"] for hit in hits], [hit["chunk_index"] for hit in hits], exclude),
    ).fetchall()
    by_place = {(row["file_id"], row["chunk_index"]): row for row in nearby}
    # a match keeps its own place in the ranking, also when it is next to a better
    # one, and a repeat of a match is already named on it
    seen = {chunk["id"] for hit in hits for chunk in [hit, *hit["duplicates"]]}
    result = []
    for hit in hits:
        for index in range(hit["chunk_index"] - 1, hit["chunk_index"] + 2):
            if index == hit["chunk_index"]:
                result.append(hit)
                continue
            row = by_place.get((hit["file_id"], index))
            if row is not None and row["id"] not in seen:
                seen.add(row["id"])
                result.append({**row, "neighbour_of": hit["id"]})
    return result


def moment(seconds: float) -> dict:
    return {"time": clock(seconds), "seconds": round(seconds, 1)}


def location(chunk: dict) -> dict:
    """Where in its file a chunk came from. Only what is known is included."""
    text = FILE_PREFIX.sub("", chunk["chunk_text"])
    kind = chunk["disk_path"].lower()
    place = {}
    if chunk["page_number"] is not None:
        place["page"] = chunk["page_number"]
    if chunk["start_seconds"] is not None:
        place |= moment(chunk["start_seconds"])
    if chunk["sheet_name"] is not None:
        place["sheet"], place["row"] = chunk["sheet_name"], chunk["row_number"]
    elif kind.endswith(".xlsx") and (match := SHEET_ROW.match(text)):
        # indexed before rows were saved, but the text itself names its row
        place["sheet"], place["row"] = match.group(1), int(match.group(2))
    elif kind.endswith(HEADING_TYPES):
        # sections nest, so the last of the leading headings is the closest
        for line in text.split("\n"):
            match = HEADING.fullmatch(line)
            if not match:
                break
            place["heading"] = match.group(1).strip()
    return place


def retrieve(question: str, folder_id: UUID | None = None, limit: int | None = None,
             candidate_limit: int | None = None, exclude: list[UUID] | None = None,
             refinement: str = "", neighbours: bool = True) -> dict:
    """The best matches for a question, and how they were found.

    `refinement` adds words to the search only; matches are still scored against
    `question`, so it widens what is found without changing what is relevant.
    A path in the question limits the search when no folder is given."""
    limit = min(limit or DEFAULT_LIMIT, MAX_CANDIDATES)
    size = min(max(candidate_limit or DEFAULT_CANDIDATES, limit), MAX_CANDIDATES)
    exclude = list(dict.fromkeys(exclude or []))
    query = f"{question} {refinement}".strip()
    vector = embed_texts([query], "search_query: ")[0]

    with db_session() as cur:
        folder = folder_id or folder_in_question(question, cur)
        candidates, more = find_candidates(cur, query, vector, folder, exclude, size)
        # later rounds, which exclude what was seen, would only repeat them
        pictures = [] if exclude else find_pictures(cur, vector, folder)

    # no database connection is held while the model runs
    fallback_reason = rank(question, candidates)
    hits = candidates[:limit]

    with db_session() as cur:
        chunks = add_neighbours(cur, hits, exclude) if neighbours else list(hits)
        folder_ids = {found["folder_id"] for found in [*chunks, *pictures]} | {folder}
        paths = {row["leaf"]: row["path"] for row in cur.execute(
            FOLDER_PATHS_SQL, (list(folder_ids - {None}),)).fetchall()}

    for chunk in chunks:
        chunk["folder_path"] = paths.get(chunk["folder_id"], "/")
        chunk["location"] = location(chunk)

    for picture in pictures:
        picture["folder_path"] = paths.get(picture["folder_id"], "/")
        place = {"page": "page_number", "heading": "heading", "sheet": "sheet_name", "row": "row_number"}
        picture["location"] = {name: picture[column] for name, column in place.items()
                               if picture[column] is not None}
        if picture["start_seconds"] is not None:
            picture["location"] |= moment(picture["start_seconds"])

    returned = [chunk["id"] for chunk in chunks]
    returned += [copy["id"] for hit in hits for copy in hit["duplicates"]]
    returned = list(dict.fromkeys(returned))
    unseen = {chunk["id"] for chunk in candidates} - set(returned)
    return {
        "chunks": chunks,
        "pictures": pictures,
        "returned_ids": returned,
        "candidate_count": len(candidates),
        "result_count": len(hits),
        "more_available": more or bool(unseen),
        "reranked": bool(candidates) and not fallback_reason,
        "fallback_reason": fallback_reason,
        "limit": limit,
        "candidate_limit": size,
        "excluded_count": len(exclude),
        "folder_path": paths.get(folder, "/"),
    }
