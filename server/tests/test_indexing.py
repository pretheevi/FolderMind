"""Page numbers are saved with PDF chunks and survive a copy."""
from unittest.mock import patch
from uuid import uuid4

from search import rag
from document.doc_loader import DocLoader
from db.file_folder_query import FileFolderHandler
from tests.support import DatabaseTest, vector


class PageNumbers(DatabaseTest):
    def test_blank_pages_do_not_shift_the_numbers(self):
        with patch.object(DocLoader, "_load_pdf", return_value=["one", "  ", "three"]):
            self.assertEqual(DocLoader("a.pdf").load_pages(), (["one", "three"], [1, 3]))

    def test_saved_and_copied(self):
        files = FileFolderHandler(self.cur)
        original = files.create_file(uuid4(), "a.pdf", None, "storage/a.pdf", None, 1)
        with patch.object(rag, "embed_texts", side_effect=lambda t, _: [vector(0.5) for _ in t]):
            rag.index_file(original["id"], "a.pdf", ["short", "long. " * 200], pages=[2, 5])
        copy = files.copy_file(uuid4(), original, None, "storage/b.pdf")
        for file_id in (original["id"], copy["id"]):
            pages = [r["page_number"] for r in self.cur.execute(
                "SELECT page_number FROM document_chunks WHERE file_id = %s ORDER BY chunk_index;",
                (file_id,)).fetchall()]
            self.assertEqual(pages[0], 2)
            self.assertGreater(len(pages), 2)
            self.assertEqual(set(pages[1:]), {5})
