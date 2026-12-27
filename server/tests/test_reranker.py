"""The reranker itself, with a fake model in place of the real one."""
import json
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import numpy

from search import reranker as module
from search.reranker import Reranker, RerankerUnavailable, open_tokenizer


class FakeTokenizer:
    class Item:
        def __init__(self, text):
            self.ids = [len(text)] * len(text)
            self.type_ids = [0] * len(text)

    def encode_batch(self, pairs):
        return [self.Item(text) for _, text in pairs]

    def token_to_id(self, token):
        return 1 if token == "<pad>" else None


class FakeSession:
    """Longer texts get higher scores."""

    class Input:
        def __init__(self, name):
            self.name = name

    def get_inputs(self):
        return [self.Input("input_ids"), self.Input("attention_mask")]

    def run(self, _, inputs):
        assert set(inputs) == {"input_ids", "attention_mask"}
        return [inputs["attention_mask"].sum(axis=1, keepdims=True).astype(numpy.float32) - 5]


class RerankerTest(unittest.TestCase):
    def setUp(self):
        enabled = patch.object(module, "ENABLED", True)
        enabled.start()
        self.addCleanup(enabled.stop)
        self.reranker = Reranker("fake/model", "model.onnx")

    def opens(self, **behaviour):
        return patch.object(self.reranker, "_open", **behaviour)

    def test_scores_keep_the_given_order_across_batches(self):
        texts = ["a" * n for n in (9, 1, 5, 7, 2, 8, 3)]
        with self.opens(return_value=(FakeTokenizer(), FakeSession())):
            scores = self.reranker.score("q", texts)
        self.assertEqual(sorted(range(7), key=scores.__getitem__),
                         sorted(range(7), key=lambda i: len(texts[i])))
        self.assertAlmostEqual(scores[2], 0.5)
        self.assertTrue(all(0 <= s <= 1 for s in scores))

    def test_the_model_is_loaded_once_for_parallel_searches(self):
        def slow():
            time.sleep(0.05)
            return FakeTokenizer(), FakeSession()

        with self.opens(side_effect=slow) as opened:
            threads = [threading.Thread(target=self.reranker.score, args=("q", ["abc"]))
                       for _ in range(5)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(opened.call_count, 1)

    def test_nothing_to_score_does_not_load_the_model(self):
        with self.opens(side_effect=AssertionError) as opened:
            self.assertEqual(self.reranker.score("q", []), [])
        opened.assert_not_called()

    def test_a_failed_load_is_reported_and_not_repeated_at_once(self):
        with self.opens(side_effect=OSError("bad file")) as opened, self.assertLogs("uvicorn.error"):
            for _ in range(3):
                with self.assertRaisesRegex(RerankerUnavailable, "could not be loaded"):
                    self.reranker.score("q", ["a"])
        self.assertEqual(opened.call_count, 1)

    def test_failures_while_scoring_are_controlled(self):
        with self.opens(return_value=(FakeTokenizer(), FakeSession())):
            with patch.object(FakeSession, "run", side_effect=RuntimeError("out of memory")), \
                    self.assertLogs("uvicorn.error"):
                with self.assertRaisesRegex(RerankerUnavailable, "failed on this search"):
                    self.reranker.score("q", ["a"])
            with patch.object(self.reranker, "_infer", return_value=[float("nan")]):
                with self.assertRaisesRegex(RerankerUnavailable, "unusable"):
                    self.reranker.score("q", ["a"])

    def test_can_be_turned_off(self):
        with patch.object(module, "ENABLED", False), self.opens(side_effect=AssertionError):
            self.reranker.warm_up()
            with self.assertRaisesRegex(RerankerUnavailable, "turned off"):
                self.reranker.score("q", ["a"])

    def test_a_missing_model_says_how_to_get_it(self):
        missing = Reranker("foldermind-tests/not-a-real-model", "model.onnx")
        with self.assertLogs("uvicorn.error"), \
                self.assertRaisesRegex(RerankerUnavailable, "python -m search.reranker"):
            missing.score("q", ["a"])


class RealTokenizer(unittest.TestCase):
    """Uses the tokenizers library itself, with a four-word vocabulary."""

    def test_long_chunks_are_cut_and_the_question_is_kept(self):
        vocabulary = {"[UNK]": 0, "<pad>": 1, "why": 2, "word": 3}
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "tokenizer.json")
            with open(path, "w") as file:
                json.dump({
                    "version": "1.0", "truncation": None, "padding": None, "added_tokens": [],
                    "normalizer": None, "pre_tokenizer": {"type": "Whitespace"},
                    "post_processor": None, "decoder": None,
                    "model": {"type": "WordLevel", "vocab": vocabulary, "unk_token": "[UNK]"},
                }, file)
            tokenizer = open_tokenizer(path, max_tokens=6)
        [long, short] = tokenizer.encode_batch([("why why", "word " * 50), ("why", "word")])
        self.assertEqual(long.ids, [2, 2, 3, 3, 3, 3])
        self.assertEqual(short.ids, [2, 3])
        self.assertEqual(len(short.type_ids), 2)
        self.assertEqual(tokenizer.token_to_id("<pad>"), 1)
