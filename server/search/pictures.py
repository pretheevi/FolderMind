"""Makes pictures searchable in two ways: by how they look, and by the words in them.

The look is one embedding that can be compared with the embedding of a question,
because the picture model was trained to match nomic-embed-text v1.5. The words
become ordinary chunks. Both models run on the CPU. The server never downloads
them; run `python -m search.pictures` once to do that.
"""
import logging
import threading
import time
from uuid import UUID

from document.picture import SETUP, PictureSearchUnavailable, open_picture, word_reader
from search import rag
from search.reranker import THREADS

logger = logging.getLogger("uvicorn.error")

MODEL = "nomic-ai/nomic-embed-vision-v1.5"
# as accurate as the full model on ten test pictures, and a quarter of its size
MODEL_FILE = "onnx/model_int8.onnx"
REVISION = "e3a725bce72db07ca4adb1d83da08903f3ee02f8"
SIDE = 224  # pixels; the model sees every picture as a small square
MEAN = (0.48145466, 0.4578275, 0.40821073)
SPREAD = (0.26862954, 0.26130258, 0.27577711)


class LookModel:
    def __init__(self):
        self._lock = threading.Lock()  # one picture at a time, to save memory
        self._session = None

    def load(self) -> None:
        if self._session is not None:
            return
        try:
            import onnxruntime
            from huggingface_hub import hf_hub_download
            from huggingface_hub.errors import LocalEntryNotFoundError
        except ImportError as error:
            raise PictureSearchUnavailable(SETUP) from error
        try:
            path = hf_hub_download(MODEL, MODEL_FILE, revision=REVISION, local_files_only=True)
        except LocalEntryNotFoundError as error:
            raise PictureSearchUnavailable(SETUP) from error
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = THREADS
        self._session = onnxruntime.InferenceSession(path, options, providers=["CPUExecutionProvider"])

    def embed(self, picture) -> list[float]:
        import numpy

        pixels = numpy.asarray(picture.resize((SIDE, SIDE), 3), numpy.float32) / 255  # 3: bicubic
        pixels = ((pixels - MEAN) / SPREAD).transpose(2, 0, 1)[None].astype(numpy.float32)
        with self._lock:
            self.load()
            layers = self._session.run(None, {self._session.get_inputs()[0].name: pixels})[0]
        look = layers[0, 0]
        return (look / numpy.linalg.norm(look)).tolist()


look_model = LookModel()  # shared by every request in this process


def check_ready() -> None:
    """Raises PictureSearchUnavailable, so an upload can be refused with a reason."""
    look_model.load()
    word_reader.load()


def index_picture(file_id: UUID, filename: str, path: str) -> None:
    started = time.perf_counter()
    picture = open_picture(path)
    look = look_model.embed(picture)
    with rag.db_session() as cur:  # saved first, because reading the words takes longer
        cur.execute(
            """
            INSERT INTO picture_looks (file_id, embedding, width, height) VALUES (%s, %s, %s, %s)
            ON CONFLICT (file_id) DO UPDATE
            SET embedding = EXCLUDED.embedding, width = EXCLUDED.width, height = EXCLUDED.height;
            """,
            (file_id, look, picture.width, picture.height),
        )
    words = word_reader.read(picture)
    logger.info("%s: picture read in %.1fs, %d characters of text",
                filename, time.perf_counter() - started, len(words))
    if words:
        rag.index_file(file_id, filename, [words])
    else:
        rag.set_status(file_id, "ready")


def index_picture_in_background(file_id: UUID, filename: str, path: str) -> None:
    try:
        index_picture(file_id, filename, path)
    except Exception:
        logger.exception("%s: indexing failed", filename)
        rag.set_status(file_id, "failed")


if __name__ == "__main__":
    from huggingface_hub import hf_hub_download

    print("Saved", hf_hub_download(MODEL, MODEL_FILE, revision=REVISION))
    word_reader.load(download=True)
    check_ready()
    print("Picture search is ready.")
