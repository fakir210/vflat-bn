import json
import os
import unittest
import zipfile

from base import FIX, TempDirTest
from booklib.providers import base, google_vision, tesseract, vflat

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class VflatImportTests(TempDirTest):
    def test_txt_pages(self):
        out = self.path("pages")
        vflat.import_path(os.path.join(FIX, "vflat"), out)
        docs = base.load_pages(out)
        self.assertEqual([d["page"] for d in docs], [1, 2, 3])
        self.assertEqual(docs[0]["provider"], "vflat")
        self.assertIn("প্রথম অধ্যায়", docs[0]["blocks"][0]["text"])

    def test_docx_pages_and_paragraphs(self):
        doc = (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<w:document xmlns:w="{W}"><w:body>'
            '<w:p><w:r><w:t>প্রথম অনুচ্ছেদ।</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>দ্বিতীয়</w:t></w:r>'
            '<w:r><w:br w:type="page"/></w:r>'
            '<w:r><w:t>নতুন পৃষ্ঠা।</w:t></w:r></w:p>'
            '</w:body></w:document>'
        )
        docx = self.path("book.docx")
        with zipfile.ZipFile(docx, "w") as z:
            z.writestr("word/document.xml", doc)
        out = self.path("pages")
        vflat.import_path(docx, out)
        docs = base.load_pages(out)
        self.assertEqual(len(docs), 2)
        self.assertTrue(docs[0]["meta"]["structured"])
        texts = [b["text"] for b in docs[0]["blocks"]]
        self.assertEqual(texts, ["প্রথম অনুচ্ছেদ।", "দ্বিতীয়"])
        self.assertEqual(docs[1]["blocks"][0]["text"], "নতুন পৃষ্ঠা।")

    def test_zip_export(self):
        zpath = self.path("export.zip")
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("page1.txt", "প্রথম পৃষ্ঠা।")
            z.writestr("page2.txt", "দ্বিতীয় পৃষ্ঠা।")
        out = self.path("pages")
        vflat.import_path(zpath, out)
        docs = base.load_pages(out)
        self.assertEqual(len(docs), 2)
        self.assertIn("প্রথম", docs[0]["blocks"][0]["text"])

    def test_page_marker_split(self):
        path = self.path("one.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("--- Page 1 ---\nপ্রথম।\n--- Page 2 ---\nদ্বিতীয়।\n")
        out = self.path("pages")
        vflat.import_path(path, out)
        self.assertEqual(len(base.load_pages(out)), 2)


class GoogleParseTests(unittest.TestCase):
    @staticmethod
    def word(text, brk="SPACE", conf=0.97):
        symbols = [{"text": ch} for ch in text]
        symbols[-1]["property"] = {"detectedBreak": {"type": brk}}
        return {"symbols": symbols, "confidence": conf}

    def payload(self):
        box = {"vertices": [{"x": 100, "y": 200}, {"x": 900, "y": 200},
                            {"x": 900, "y": 260}, {"x": 100, "y": 260}]}
        return {"responses": [{"fullTextAnnotation": {"pages": [{
            "width": 1000, "height": 1400,
            "blocks": [
                {"blockType": "TEXT", "boundingBox": box, "paragraphs": [
                    {"boundingBox": box, "words": [
                        self.word("বই", "SPACE"),
                        self.word("ভালো", "EOL_SURE_SPACE"),
                    ]},
                    {"boundingBox": box, "words": [self.word("দ্বিতীয়", "SPACE")]},
                ]},
                {"blockType": "IMAGE", "boundingBox": box},
            ],
        }]}}]}

    def test_parse_blocks_and_geometry(self):
        doc = google_vision.parse_response(self.payload(), 4, "/tmp/p4.png")
        self.assertEqual(doc["page"], 4)
        self.assertEqual(doc["provider"], "google")
        self.assertEqual(doc["width"], 1000)
        paragraphs = [b for b in doc["blocks"] if b["type"] == "paragraph"]
        self.assertEqual([b["text"] for b in paragraphs], ["বই ভালো", "দ্বিতীয়"])
        self.assertEqual(paragraphs[0]["bbox"], [100.0, 200.0, 900.0, 260.0])
        self.assertAlmostEqual(paragraphs[0]["confidence"], 0.97)
        self.assertTrue(any(b["type"] == "image" for b in doc["blocks"]))

    def test_api_error_is_raised(self):
        with self.assertRaises(google_vision.VisionError):
            google_vision.parse_response(
                {"responses": [{"error": {"code": 403, "message": "denied"}}]}, 1, "x")


class TesseractParseTests(unittest.TestCase):
    TSV = "\n".join([
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "5\t1\t1\t1\t1\t1\t10\t20\t30\t40\t95\tবই",
        "5\t1\t1\t1\t1\t2\t50\t20\t30\t40\t90\tভালো",
        "5\t1\t1\t1\t2\t1\t10\t70\t30\t40\t88\tদ্বিতীয়",
        "5\t1\t2\t1\t1\t1\t10\t200\t30\t40\t80\tশেষ",
    ])

    def test_paragraph_grouping(self):
        doc = tesseract._parse_tsv(self.TSV, 1, "p1.png")
        self.assertEqual(len(doc["blocks"]), 2)
        self.assertEqual(doc["blocks"][0]["text"], "বই ভালো\nদ্বিতীয়")
        self.assertEqual(doc["blocks"][0]["bbox"], [10, 20, 80, 110])
        self.assertEqual(doc["blocks"][1]["text"], "শেষ")


if __name__ == "__main__":
    unittest.main()
