"""Measures search with questions that other people wrote. Run in server/:

    python -m evaluation.public

It uses SQuAD 2.0 (https://rajpurkar.github.io/SQuAD-explorer/, CC BY-SA 4.0):
Wikipedia articles, and questions about their paragraphs. The first run downloads it
(4 MB) to evaluation/squad/, which Git ignores, and takes about ten minutes. Most of
that is embedding, which is kept there for the next run. As in evaluation.run, only
temporary tables are used, and your own files are never read.

Every fifth article is not indexed, so questions about it have no answer in the files.
"""
import hashlib
import json
import logging
import math
import random
import sys
import tempfile
import time
import urllib.request
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import numpy

from evaluation.run import POSSIBLE, STRONG, index, temporary_tables
from search import rag, retrieval
from search.reranker import RerankerUnavailable, reranker

FOLDER = Path(__file__).parent / "squad"
URL = "https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v2.0.json"
SHA256 = "80a5225e94905956a6446d296ca1093975c4d3b3260f1d6c8f68bc2ab77182d8"
ANSWERABLE, OTHERS = 300, 100  # questions of each kind
DEPTH = retrieval.DEFAULT_CANDIDATES
AROUND = 25  # characters next to the answer that a passage must hold too
WAYS = {
    "meaning only": {"hybrid_order": lambda meaning, keyword, size: meaning[:size]},
    "keywords only": {"hybrid_order": lambda meaning, keyword, size: keyword[:size]},
    "both": {},
}


def articles() -> list[dict]:
    path = FOLDER / "dev-v2.0.json"
    if not path.exists():
        FOLDER.mkdir(exist_ok=True)
        with urllib.request.urlopen(URL, timeout=60) as reply:
            data = reply.read()
        if hashlib.sha256(data).hexdigest() != SHA256:
            sys.exit("The download is not the expected file.")
        path.write_bytes(data)
    return json.loads(path.read_text(encoding="utf-8"))["data"]


class SavedEmbeddings:
    """Embeds each passage once, also over several runs."""

    def __init__(self, embed):
        self.embed, self.path = embed, FOLDER / "embeddings.npz"
        self.known = dict(numpy.load(self.path)) if self.path.exists() else {}

    def __call__(self, texts: list[str], prefix: str) -> list[list[float]]:
        keys = [hashlib.sha256(f"{rag.EMBEDDING_MODEL}\n{prefix}{text}".encode()).hexdigest() for text in texts]
        new = [(key, text) for key, text in zip(keys, texts) if key not in self.known]
        if new:
            for (key, _), vector in zip(new, self.embed([text for _, text in new], prefix)):
                self.known[key] = numpy.asarray(vector, numpy.float32)
        return [self.known[key].tolist() for key in keys]

    def save(self) -> None:
        numpy.savez(self.path, **self.known)


def one_line(text: str) -> str:
    return " ".join(text.split())


def questions(article: dict, impossible: bool) -> list[dict]:
    found = []
    for paragraph in article["paragraphs"]:
        for item in paragraph["qas"]:
            if item["is_impossible"] != impossible:
                continue
            asked = {"question": one_line(item["question"]), "file": f"{article['title']}.txt"}
            if not impossible:  # the answer with the words before or after it
                text, answer = paragraph["context"], item["answers"][0]
                start, end = answer["answer_start"], answer["answer_start"] + len(answer["text"])
                asked["any_of"] = [one_line(text[max(0, start - AROUND):end]), one_line(text[start:end + AROUND])]
            found.append(asked)
    return found


def holds_answer(chunk: dict, item: dict) -> bool:
    text = one_line(chunk["chunk_text"])
    return chunk["display_name"] == item["file"] and any(part in text for part in item["any_of"])


def search(item: dict) -> dict:
    started = time.perf_counter()
    chunks = retrieval.retrieve(item["question"], limit=DEPTH, neighbours=False)["chunks"]
    seconds = time.perf_counter() - started
    places = [at for at, chunk in enumerate(chunks, start=1) if "any_of" in item and holds_answer(chunk, item)]
    return {**item, "place": places[0] if places else None, "seconds": seconds,
            "best": chunks[0] if chunks else None}


def share(count: int, total: int) -> str:
    """A percentage, and how far chance alone may move it (95%)."""
    p = count / total
    return f"{100 * p:5.1f}% ±{196 * math.sqrt(p * (1 - p) / total):.0f}"


def line(name: str, results: list[dict]) -> None:
    def within(top):
        return share(sum(r["place"] is not None and r["place"] <= top for r in results), len(results))
    rank = sum(1 / r["place"] for r in results if r["place"]) / len(results)
    print(f"  {name:<28} first {within(1)}   top 5 {within(5)}   top {DEPTH} {within(DEPTH)}   MRR {rank:.3f}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    logging.disable(logging.INFO)
    everything = articles()
    left_out = everything[4::5]
    indexed = [article for article in everything if article not in left_out]
    pick = random.Random(7)  # the same questions each time
    saved = SavedEmbeddings(rag.embed_texts)
    reranker.warm_up()

    with temporary_tables() as cur, tempfile.TemporaryDirectory() as folder, \
            patch.object(rag, "embed_texts", saved):
        for number, article in enumerate(indexed, start=1):
            path = Path(folder, f"{article['title']}.txt")
            path.write_text("\n\n".join(p["context"] for p in article["paragraphs"]), encoding="utf-8")
            index(cur, path)
            saved.save()
            print(f"\rindexed {number} of {len(indexed)}", end="", file=sys.stderr, flush=True)
        chunks = cur.execute(
            "SELECT f.display_name, c.chunk_text FROM document_chunks c JOIN files f ON f.id = c.file_id;").fetchall()

        with_answer = pick.sample([q for a in indexed for q in questions(a, False)], ANSWERABLE)
        # splitting the text can cut an answer in two; that counts as not found
        cut = sum(not any(holds_answer(chunk, q) for chunk in chunks) for q in with_answer)
        no_article = pick.sample([q for a in left_out for q in questions(a, False)], OTHERS)
        for q in no_article:
            del q["any_of"]
        trick = pick.sample([q for a in indexed for q in questions(a, True)], OTHERS)
        print(f"\n{len(indexed)} files, {len(chunks)} passages, {len(with_answer)} questions with an answer "
              f"({cut} answers cut in two by the splitting)")

        found = [search(q) for q in with_answer]
        if found[0]["best"]["score"] is None:
            sys.exit("The reranking model is not available. Run: python -m search.reranker")
        missing, tricked = [search(q) for q in no_article], [search(q) for q in trick]
        plain = {}
        with patch.object(reranker, "score", side_effect=RerankerUnavailable("turned off")):
            for name, changes in WAYS.items():
                with patch.multiple(retrieval, **changes) if changes else nullcontext():
                    plain[name] = [search(q) for q in with_answer]

    print("\nThe passage with the answer is")
    for name, results in plain.items():
        line(name, results)
    line("both, reranked (the app)", found)
    print(f"  right file first: {share(sum(r['best']['display_name'] == r['file'] for r in found), len(found))}")
    print(f"  average time {sum(r['seconds'] for r in found) / len(found):.2f} s")

    print("\nThe first result is called       strong   possible   not sure")
    for name, results in (("right passage first", [r for r in found if r["place"] == 1]),
                          ("another passage first", [r for r in found if r["place"] != 1]),
                          ("no answer in the files", missing), ("trick question", tricked)):
        scores = [r["best"]["score"] for r in results]
        strong, unsure = sum(s >= STRONG for s in scores), sum(s < POSSIBLE for s in scores)
        print(f"  {name:<24} ({len(scores):>3}) {strong:>6} {len(scores) - strong - unsure:>10} {unsure:>10}")

    (FOLDER / "results.json").write_text(json.dumps(
        [{**{key: r.get(key) for key in ("question", "file", "any_of", "place")}, "kind": kind,
          "score": r["best"]["score"], "first_file": r["best"]["display_name"], "first_text": r["best"]["chunk_text"]}
         for kind, results in (("answer", found), ("no article", missing), ("trick", tricked)) for r in results],
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nEvery question and its first result: {FOLDER / 'results.json'}")


if __name__ == "__main__":
    main()
