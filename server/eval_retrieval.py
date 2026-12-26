"""Does search fetch the expected spreadsheet row? Compares two methods.

Run from the server folder:   venv\\Scripts\\python eval_retrieval.py
"""
import sys

from rag import SEARCH_SQL, db_session, embed_texts, retrieve

SHEET = "ITG_OPEN|UI_TestCase"
CASES = [  # (question, expected row)
    ("After KNO2CQ.ACTIVE set True, Carequality button is available", 455),
    ("After activating carequality in platform manager, carequality is accessible in OP", 442),
    ("After deactivating the eFax in platform manager, user not able to send fax", 194),
    ("A doctor had their right to fax taken away and we want to give it back. "
     "What exactly do I do, and what should I see afterwards?", 199),
    ("How do I confirm that insurance claims were actually sent out after triggering the job?", 38),
]


def check(question: str, row: int, hybrid: bool, expand: bool = False) -> str:
    marker = f"## Sheet: {SHEET}\n## Row {row} |"
    hits, context = retrieve(question, hybrid=hybrid, expand=expand)
    for rank, hit in enumerate(hits, start=1):
        if marker in hit["chunk_text"]:
            return f"rank {rank}"
    if any(marker in chunk["chunk_text"] for chunk in context):
        return "neighbour"
    return "MISS"


def vector_rank(question: str, row: int, depth: int = 300) -> str:
    """How far down the vector results the expected row really is."""
    marker = f"## Sheet: {SHEET}\n## Row {row} |"
    sql = SEARCH_SQL.format(match="TRUE", scope="", order="dc.embedding <=> %(vector)s::vector")
    params = {"vector": embed_texts([question], "search_query: ")[0], "limit": depth}
    with db_session() as cur:
        for rank, hit in enumerate(cur.execute(sql, params).fetchall(), start=1):
            if marker in hit["chunk_text"]:
                return str(rank)
    return f"over {depth}"


misses = 0
results = []
for question, row in CASES:
    vector = check(question, row, hybrid=False)
    hybrid = check(question, row, hybrid=True)
    full = check(question, row, hybrid=True, expand=True)
    misses += full == "MISS"
    results.append(f"{row:>4}  {vector:<12} {hybrid:<12} {full:<12} {question[:50]}")
print(f"\n{'row':>4}  {'vector only':<12} {'hybrid':<12} {'expanded':<12} question")
print("\n".join(results))
print("\nPosition of each expected row in the vector results:")
for question, row in CASES:
    print(f"{row:>4}  {vector_rank(question, row)}")
print(f"\nApp search (expanded) found {len(CASES) - misses}/{len(CASES)}")
sys.exit(1 if misses else 0)
