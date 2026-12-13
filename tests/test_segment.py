import unittest

from base import FIX
from booklib import segment
from booklib import unicode_bn as U
from booklib.providers import vflat

TOC = ["প্রথম অধ্যায়", "দ্বিতীয় অধ্যায়"]


def page(number, paragraphs, height=1000):
    blocks = []
    y = 200
    for text in paragraphs:
        blocks.append({"type": "paragraph", "text": text,
                       "bbox": [100, y, 900, y + 60]})
        y += 100
    return {"page": number, "provider": "google", "width": 1000, "height": height,
            "blocks": blocks}


class SegmentTests(unittest.TestCase):
    def test_vflat_pages_assemble_with_toc(self):
        pages_dir = self._tmpdir()
        from booklib.providers import base
        docs = base.load_pages(pages_dir)
        self.assertEqual(len(docs), 3)
        book = segment.assemble(docs, metadata={"title": "পরীক্ষা"}, toc=TOC)
        self.assertEqual([c["title"] for c in book["chapters"]], TOC)
        text = " ".join(p for c in book["chapters"] for p in c["paragraphs"])
        self.assertNotIn("তিন গোয়েন্দা", text)  # running head dropped
        self.assertNotRegex(text, r"(?:^|\s)[১২৩](?:\s|$)")  # page numbers dropped
        self.assertIn("এটি একটি পরীক্ষামুলক বই", text)
        self.assertEqual(book["source"]["pages"], 3)

    def test_structured_header_and_footer_dropped(self):
        docs = [
            {"page": 1, "provider": "google", "width": 1000, "height": 1000, "blocks": [
                {"type": "paragraph", "text": "তিন গোয়েন্দা", "bbox": [100, 20, 900, 60]},
                {"type": "paragraph", "text": "প্রথম অনুচ্ছেদ এখানে আছে।", "bbox": [100, 200, 900, 260]},
                {"type": "paragraph", "text": "১", "bbox": [480, 950, 520, 980]},
            ]},
            {"page": 2, "provider": "google", "width": 1000, "height": 1000, "blocks": [
                {"type": "paragraph", "text": "তিন গোয়েন্দা", "bbox": [100, 20, 900, 60]},
                {"type": "paragraph", "text": "দ্বিতীয় অনুচ্ছেদ এখানে আছে।", "bbox": [100, 200, 900, 260]},
                {"type": "paragraph", "text": "২", "bbox": [480, 950, 520, 980]},
            ]},
        ]
        book = segment.assemble(docs, metadata={"title": "বই"})
        text = " ".join(p for c in book["chapters"] for p in c["paragraphs"])
        self.assertNotIn("তিন গোয়েন্দা", text)
        self.assertNotIn("১", text.split())
        self.assertIn(U.normalize("প্রথম অনুচ্ছেদ"), text)
        self.assertIn(U.normalize("দ্বিতীয় অনুচ্ছেদ"), text)

    def test_docx_paragraphs_are_declared(self):
        docs = [{"page": 1, "provider": "vflat", "width": None, "height": None,
                 "meta": {"structured": True},
                 "blocks": [{"type": "paragraph", "text": "প্রথম প্যারা।", "bbox": None},
                            {"type": "paragraph", "text": "দ্বিতীয় প্যারা।", "bbox": None}]}]
        book = segment.assemble(docs, metadata={"title": "বই"})
        expected = [U.normalize("প্রথম প্যারা।"), U.normalize("দ্বিতীয় প্যারা।")]
        self.assertEqual(book["chapters"][0]["paragraphs"], expected)

    def test_toc_missing_title_warns(self):
        docs = [{"page": 1, "provider": "vflat", "width": None, "height": None,
                 "meta": {"structured": True},
                 "blocks": [{"type": "paragraph", "text": "শুধু একটি বাক্য আছে।", "bbox": None}]}]
        book = segment.assemble(docs, metadata={"title": "বই"}, toc=["অন্য অধ্যায়"])
        self.assertTrue(any("not found" in w for w in book["warnings"]))

    def test_heading_detection_fallback(self):
        docs = [{"page": 1, "provider": "vflat", "width": None, "height": None,
                 "meta": {"structured": True},
                 "blocks": [{"type": "paragraph", "text": "নতুন গল্প", "bbox": None},
                            {"type": "paragraph", "text": "একটি বাক্য এখানে আছে।", "bbox": None},
                            {"type": "paragraph", "text": "আরেকটি বাক্য আছে।", "bbox": None}]}]
        book = segment.assemble(docs, metadata={"title": "বই"})
        titles = [c["title"] for c in book["chapters"]]
        self.assertIn("নতুন গল্প", titles)

    def _tmpdir(self):
        import tempfile, shutil
        d = tempfile.mkdtemp(prefix="seg-")
        self.addCleanup(shutil.rmtree, d, True)
        out = d + "/pages"
        vflat.import_path(FIX + "/vflat", out)
        return out


if __name__ == "__main__":
    unittest.main()
