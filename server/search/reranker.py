"""Scores how well a chunk answers a question, with a local cross-encoder.

Separate from the embedding model: embeddings compare a question and a chunk
that were read apart, while this reads the two together. That is more accurate
but slower, so only the candidates that search has already found are scored.

The model runs on the CPU with ONNX Runtime. The server never downloads it;
run `python -m search.reranker` once to do that.
"""
import logging
import math
import os
import threading
import time

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger("uvicorn.error")

# Small and English. onnx-community/bge-reranker-v2-m3-ONNX is larger and reads many
# languages, but took about 20 seconds a search on a 4-core laptop, against 1.
DEFAULT_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"
ENABLED = os.getenv("RERANKER_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"}
MODEL = os.getenv("RERANKER_MODEL", DEFAULT_MODEL)
MODEL_FILE = os.getenv("RERANKER_FILE", "onnx/model_int8.onnx")
MAX_TOKENS = int(os.getenv("RERANKER_MAX_TOKENS", "512"))
# half the cores by default, so a search does not starve file indexing
THREADS = int(os.getenv("RERANKER_THREADS", "0")) or max(1, (os.cpu_count() or 2) // 2)
BATCH_SIZE = 4
RETRY_AFTER = 60  # seconds before trying again to load a model that failed


class RerankerUnavailable(Exception):
    """The message is safe to show to whoever is searching."""


def import_libraries() -> None:
    """Load the native libraries now instead of on the first search.

    On Windows, loading them hangs while another thread waits for input on
    stdin, which is what an MCP server does. So it calls this before it starts."""
    if not ENABLED:
        return
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except ImportError:
        pass  # reported on the first search


def open_tokenizer(path: str, max_tokens: int = MAX_TOKENS):
    from tokenizers import Tokenizer, Truncation

    tokenizer = Tokenizer.from_file(path)
    # cut the chunk, never the question
    tokenizer.truncation = Truncation(max_tokens, strategy="only_second")
    tokenizer.padding = None  # batches are padded in _infer
    return tokenizer.compile()


class Reranker:
    def __init__(self, model: str = MODEL, model_file: str = MODEL_FILE):
        self.model = model
        self.model_file = model_file
        self._lock = threading.Lock()  # one load, however many searches arrive
        self._session = None
        self._tokenizer = None
        self._error = ""
        self._failed_at = 0.0

    def _load(self) -> None:
        if self._session is not None:
            return
        with self._lock:
            if self._session is not None:
                return
            if self._error and time.monotonic() - self._failed_at < RETRY_AFTER:
                raise RerankerUnavailable(self._error)
            started = time.perf_counter()
            try:
                tokenizer, session = self._open()
            except Exception as error:
                self._error = (
                    str(error) if isinstance(error, RerankerUnavailable)
                    else f"The reranking model {self.model} could not be loaded."
                )
                self._failed_at = time.monotonic()
                logger.warning("reranker: %s (%s)", self._error, type(error).__name__)
                raise RerankerUnavailable(self._error) from error
            self._error = ""
            self._tokenizer = tokenizer
            self._session = session  # last, because it marks the model as ready
            logger.info("reranker: %s loaded in %.1fs, %d threads",
                        self.model, time.perf_counter() - started, THREADS)

    def _open(self):
        try:
            import onnxruntime
            from huggingface_hub import hf_hub_download
            from huggingface_hub.errors import LocalEntryNotFoundError
            import tokenizers  # noqa: F401, checked here for a clear message
        except ImportError as error:
            raise RerankerUnavailable(
                f"Reranking needs the Python package {error.name}."
            ) from error
        try:
            tokenizer_path = hf_hub_download(self.model, "tokenizer.json", local_files_only=True)
            model_path = hf_hub_download(self.model, self.model_file, local_files_only=True)
        except LocalEntryNotFoundError as error:
            raise RerankerUnavailable(
                "The reranking model is not downloaded. Run `python -m search.reranker` in server/."
            ) from error

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = THREADS
        return open_tokenizer(tokenizer_path), onnxruntime.InferenceSession(
            model_path, options, providers=["CPUExecutionProvider"]
        )

    def warm_up(self) -> None:
        """Load ahead of the first search. A failure is logged, never raised."""
        if not ENABLED:
            return
        try:
            self._load()
        except RerankerUnavailable:
            pass

    def score(self, question: str, texts: list[str]) -> list[float]:
        """Relevance of each text to the question, 0 to 1, in the given order.
        Raises RerankerUnavailable if the model cannot be used."""
        if not ENABLED:
            raise RerankerUnavailable("Reranking is turned off.")
        if not texts:
            return []
        self._load()
        try:
            scores = self._infer(question, texts)
        except Exception as error:
            logger.exception("reranker: scoring failed")
            raise RerankerUnavailable("The reranking model failed on this search.") from error
        if len(scores) != len(texts) or not all(map(math.isfinite, scores)):
            raise RerankerUnavailable("The reranking model returned unusable scores.")
        return scores

    def _infer(self, question: str, texts: list[str]) -> list[float]:
        import numpy

        # a very long question would leave no room for the chunk
        question = question[:1000]
        encoded = self._tokenizer.encode_batch([(question, text) for text in texts])
        wanted = {item.name for item in self._session.get_inputs()}
        scores = [0.0] * len(texts)
        # similar lengths together, so little time is spent on padding
        order = sorted(range(len(texts)), key=lambda i: len(encoded[i].ids))
        for start in range(0, len(order), BATCH_SIZE):
            batch = order[start:start + BATCH_SIZE]
            longest = max(len(encoded[i].ids) for i in batch)
            inputs = {
                name: numpy.zeros((len(batch), longest), dtype=numpy.int64)
                for name in ("input_ids", "attention_mask", "token_type_ids")
            }
            inputs["input_ids"].fill(self._pad_id())
            for row, i in enumerate(batch):
                item = encoded[i]
                used = len(item.ids)
                inputs["input_ids"][row, :used] = item.ids
                inputs["attention_mask"][row, :used] = 1
                inputs["token_type_ids"][row, :used] = item.type_ids
            output = self._session.run(
                None, {name: value for name, value in inputs.items() if name in wanted}
            )[0]
            for row, i in enumerate(batch):
                logit = float(output[row].reshape(-1)[0])
                scores[i] = 1 / (1 + math.exp(-max(-60.0, min(60.0, logit))))
        return scores

    def _pad_id(self) -> int:
        for token in ("<pad>", "[PAD]"):
            found = self._tokenizer.token_to_id(token)
            if found is not None:
                return found
        return 0


reranker = Reranker()  # shared by every request in this process


def download(model: str = MODEL, model_file: str = MODEL_FILE) -> None:
    from huggingface_hub import hf_hub_download

    for name in ("tokenizer.json", model_file):
        print("Saved", hf_hub_download(model, name))


if __name__ == "__main__":
    print(f"Downloading {MODEL} ({MODEL_FILE})")
    download()
