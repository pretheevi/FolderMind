from search.retrieval import DEFAULT_LIMIT, MAX_CANDIDATES, find_candidates, hybrid_order, retrieve
from tests.support import QUESTION_VECTOR, DatabaseTest


def ids(found, matches_only=True):
    return [c["id"] for c in found["chunks"] if not (matches_only and "neighbour_of" in c)]


class HybridSearch(DatabaseTest):
    def test_finds_by_meaning_and_by_keyword(self):
        # more close chunks than the pool holds, so only its words can find "zebra"
        self.file("many.txt", [(f"filler number{n}", 0.9 - n / 100) for n in range(30)])
        [zebra] = self.file("other.txt", [("the zebra code", 0.0)])
        found = retrieve("where is zebra", neighbours=False, limit=20, candidate_limit=20)
        by_id = {c["id"]: c for c in found["chunks"]}
        self.assertEqual(by_id[zebra]["found_by"], ["keywords"])
        self.assertIn(["meaning"], [c["found_by"] for c in found["chunks"]])

    def test_a_chunk_found_by_both_searches_appears_once(self):
        [both] = self.file("a.txt", [("zebra crossing", 0.9)])
        found = retrieve("zebra", neighbours=False)
        self.assertEqual(ids(found), [both])
        self.assertEqual(found["chunks"][0]["found_by"], ["meaning", "keywords"])
        self.assertEqual(found["candidate_count"], 1)

    def test_same_text_in_a_copied_file_is_returned_once_and_named(self):
        [first] = self.file("a.txt", [("same words", 0.9)])
        [second] = self.file("Copy of a.txt", [("same words", 0.8)])
        found = retrieve("anything")
        self.assertEqual(ids(found), [first])
        self.assertEqual([d["id"] for d in found["chunks"][0]["duplicates"]], [second])
        self.assertCountEqual(found["returned_ids"], [first, second])

    def test_hybrid_order_keeps_eight_by_meaning_then_two_by_keyword(self):
        order = hybrid_order(list(range(20)), [100, 3, 101, 102], 25)
        self.assertEqual(order[:10], [0, 1, 2, 3, 4, 5, 6, 7, 100, 101])
        self.assertEqual(len(order), len(set(order)))
        self.assertCountEqual(order, [*range(20), 100, 101, 102])

    def test_empty_results(self):
        found = retrieve("anything")
        self.assertEqual((found["chunks"], found["returned_ids"]), ([], []))
        self.assertEqual((found["candidate_count"], found["result_count"]), (0, 0))
        self.assertFalse(found["more_available"])

    def test_refinement_widens_the_search_but_not_the_scoring(self):
        self.file("a.txt", [("session expired", 0.5)])
        found = retrieve("login timeout", refinement="session expired")
        self.assertEqual(self.embedded, ["login timeout session expired"])
        self.assertEqual(self.scored[0][0], "login timeout")
        self.assertIn("keywords", found["chunks"][0]["found_by"])

    def test_every_chunk_is_compared_instead_of_using_the_approximate_index(self):
        self.file("a.txt", [("red", 0.9)])
        settings = []
        test = self

        class Watcher:
            def execute(self, sql, params=None):
                if "<=>" in sql:
                    row = test.cur.execute("SHOW enable_indexscan").fetchone()
                    settings.append(row["enable_indexscan"])
                return test.cur.execute(sql, params)

        find_candidates(Watcher(), "red", QUESTION_VECTOR, None, [], 5)
        self.assertEqual(settings, ["off"])
        self.assertEqual(self.cur.execute("SHOW enable_indexscan").fetchone(),
                         {"enable_indexscan": "on"})


class Reranking(DatabaseTest):
    def test_the_reranker_decides_the_order(self):
        low, high, middle = self.file("a.txt", [("red", 0.9), ("green", 0.5), ("blue", 0.7)])
        self.scores = {"red": 0.2, "green": 0.95, "blue": 0.6}
        found = retrieve("colour", neighbours=False)
        self.assertEqual(ids(found), [high, middle, low])
        self.assertEqual([c["score"] for c in found["chunks"]], [0.95, 0.6, 0.2])
        self.assertTrue(found["reranked"])

    def test_a_match_next_to_a_better_one_keeps_its_rank(self):
        a, b, c, far = self.file("a.txt", [("aa", 0.9), ("bb", 0.9), ("cc", 0.9), ("dd", 0.9)])
        self.scores = {"bb": 0.9, "dd": 0.8, "aa": 0.7, "cc": 0.6}
        self.assertEqual(ids(retrieve("x"), matches_only=False), [b, far, a, c])

    def test_it_can_lift_a_chunk_from_beyond_the_old_top_ten(self):
        chunks = self.file("a.txt", [(f"item{n:02}", 0.9 - n / 100) for n in range(20)])
        self.scores = {"item18": 0.99}
        self.assertEqual(ids(retrieve("x", limit=1, neighbours=False)), [chunks[18]])

    def test_falls_back_to_the_hybrid_order(self):
        chunks = self.file("a.txt", [("red", 0.9), ("green", 0.5), ("blue", 0.7)])
        self.break_reranker("The model is not downloaded.")
        found = retrieve("colour", neighbours=False)
        self.assertEqual(ids(found), [chunks[0], chunks[2], chunks[1]])
        self.assertFalse(found["reranked"])
        self.assertEqual(found["fallback_reason"], "The model is not downloaded.")
        self.assertEqual([c["score"] for c in found["chunks"]], [None] * 3)
        self.assertAlmostEqual(found["chunks"][0]["similarity"], 0.9, places=5)


class Scope(DatabaseTest):
    def setUp(self):
        super().setUp()
        self.work = self.folder("Work")
        self.qa = self.folder("QA", self.work)
        self.home = self.folder("Home")
        [self.in_qa] = self.file("qa.txt", [("in qa", 0.5)], self.qa)
        [self.in_home] = self.file("home.txt", [("in home", 0.9)], self.home)

    def test_a_folder_includes_its_subfolders_only(self):
        found = retrieve("x", folder_id=self.work)
        self.assertEqual(ids(found), [self.in_qa])
        self.assertEqual(found["folder_path"], "/Work")
        self.assertEqual(found["chunks"][0]["folder_path"], "/Work/QA")

    def test_a_path_in_the_question_limits_the_search(self):
        self.assertEqual(ids(retrieve("what is in /Work/QA")), [self.in_qa])

    def test_a_given_folder_wins_over_a_path_in_the_question(self):
        self.assertEqual(ids(retrieve("compare /Home", folder_id=self.qa)), [self.in_qa])

    def test_a_small_folder_is_found_behind_many_closer_chunks(self):
        self.file("big.txt", [(f"n{n}", 0.99 - n / 10000) for n in range(400)], self.home)
        self.assertEqual(ids(retrieve("x", folder_id=self.qa)), [self.in_qa])


class Rounds(DatabaseTest):
    def test_excluded_chunks_do_not_come_back_even_as_neighbours(self):
        first, second, third = self.file("a.txt", [("one", 0.9), ("two", 0.8), ("three", 0.7)])
        found = retrieve("x", exclude=[first, first])
        self.assertCountEqual(ids(found, matches_only=False), [second, third])
        self.assertEqual(found["excluded_count"], 1)

    def test_an_excluded_keyword_match_does_not_come_back(self):
        [only] = self.file("a.txt", [("zebra", 0.9)])
        self.assertEqual(retrieve("zebra", exclude=[only])["chunks"], [])

    def test_rounds_never_repeat_and_come_to_an_end(self):
        everything = self.file("a.txt", [(f"item{n:02}", 0.9 - n / 100) for n in range(23)])
        seen, rounds, more = [], 0, True
        while more:
            found = retrieve("x", limit=3, candidate_limit=5, exclude=seen)
            self.assertFalse(set(seen) & set(found["returned_ids"]))
            self.assertTrue(found["returned_ids"])
            seen += found["returned_ids"]
            more = found["more_available"]
            rounds += 1
            self.assertLess(rounds, 24)
        self.assertCountEqual(seen, everything)

    def test_more_available_is_only_claimed_when_there_is_more(self):
        self.file("a.txt", [(f"item{n}", 0.5) for n in range(5)])
        self.assertFalse(retrieve("x", limit=5, candidate_limit=5)["more_available"])
        self.assertTrue(retrieve("x", limit=1, neighbours=False)["more_available"])
        self.assertTrue(retrieve("x", limit=4, candidate_limit=4, neighbours=False)["more_available"])

    def test_limits(self):
        self.file("a.txt", [(f"item{n}", 0.5) for n in range(MAX_CANDIDATES + 20)])
        found = retrieve("x", neighbours=False)
        self.assertEqual((found["result_count"], found["candidate_count"]), (DEFAULT_LIMIT, 25))
        found = retrieve("x", limit=5000, candidate_limit=5000, neighbours=False)
        self.assertEqual((found["result_count"], found["candidate_limit"]), (MAX_CANDIDATES,) * 2)
        self.assertEqual(retrieve("x", limit=40, candidate_limit=10)["candidate_limit"], 40)


class Sources(DatabaseTest):
    def place(self, name, text, **options):
        self.file(name, [(text, 0.9)], **options)
        return retrieve("x")["chunks"][0]["location"]

    def test_pdf_page(self):
        self.assertEqual(self.place("a.pdf", "text", pages=[7]), {"page": 7})

    def test_saved_excel_row(self):
        rows = self.sheet_rows("Login", [12])
        self.assertEqual(self.place("a.xlsx", "## Sheet: Login\n## Row 12\nID: 1", rows=rows),
                         {"sheet": "Login", "row": 12})

    def test_excel_row_indexed_before_rows_were_saved(self):
        self.assertEqual(self.place("a.xlsx", "## Sheet: A | B\n## Row 3 | Title: x\nTitle: x"),
                         {"sheet": "A | B", "row": 3})

    def test_closest_heading(self):
        self.assertEqual(self.place("a.md", "# Guide\n## Login\nText"), {"heading": "Login"})

    def test_nothing_is_made_up(self):
        self.assertEqual(self.place("a.txt", "# only a comment\ntext"), {})
        self.assertEqual(self.place("b.pdf", "text"), {})

    def test_neighbours_name_the_match_they_belong_to(self):
        before, match, after = self.file("a.txt", [("b", 0.1), ("hit", 0.9), ("a", 0.1)])
        self.scores = {"hit": 0.9}
        found = retrieve("x", limit=1)
        self.assertEqual(ids(found, matches_only=False), [before, match, after])
        self.assertEqual([c.get("neighbour_of") for c in found["chunks"]], [match, None, match])
        self.assertEqual(found["result_count"], 1)
