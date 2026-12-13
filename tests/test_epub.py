import base64
import os
import unittest
import xml.etree.ElementTree as ET
import zipfile

from base import TempDirTest
from booklib import epub

# 1x1 transparent PNG
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def sample_book():
    return {
        "metadata": {
            "title": "পরীক্ষা বই",
            "author": "লেখক",
            "publisher": "প্রকাশক",
            "isbn": "9780000000000",
            "series": "সিরিজ",
            "series_index": 1,
            "description": "একটি পরীক্ষামূলক বই।",
            "colophon": ["প্রকাশক: কেউ"],
        },
        "chapters": [
            {"title": "প্রথম অধ্যায়", "paragraphs": ["প্রথম প্যারা।", "দ্বিতীয় প্যারা।"]},
            {"title": "দ্বিতীয় অধ্যায়", "paragraphs": ["তৃতীয় প্যারা।"]},
        ],
    }


class EpubTests(TempDirTest):
    def test_build_and_validate(self):
        out = self.path("book.epub")
        epub.build(sample_book(), out)
        ok, problems = epub.validate(out)
        self.assertTrue(ok, problems)
        with zipfile.ZipFile(out) as z:
            infos = z.infolist()
            self.assertEqual(infos[0].filename, "mimetype")
            self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(z.read("mimetype"), b"application/epub+zip")
            nav = z.read("OEBPS/nav.xhtml").decode()
            self.assertIn("প্রথম অধ্যায়", nav)
            opf = ET.fromstring(z.read("OEBPS/content.opf"))
            ns = {"opf": "http://www.idpf.org/2007/opf"}
            items = opf.findall(".//opf:manifest/opf:item", ns)
            self.assertTrue(any(i.get("properties") == "nav" for i in items))
            spine = opf.findall(".//opf:spine/opf:itemref", ns)
            self.assertGreaterEqual(len(spine), 5)

    def test_publisher_metadata_is_only_written_when_nonblank(self):
        publisher_tag = ".//{http://purl.org/dc/elements/1.1/}publisher"
        for label, include, value in (
            ("missing", False, None),
            ("empty", True, ""),
            ("whitespace", True, "  \t"),
            ("provided", True, "প্রকাশক & সহযোগী"),
        ):
            with self.subTest(case=label):
                book = sample_book()
                if include:
                    book["metadata"]["publisher"] = value
                else:
                    book["metadata"].pop("publisher")
                out = self.path(f"publisher-{label}.epub")
                epub.build(book, out)
                with zipfile.ZipFile(out) as archive:
                    opf = ET.fromstring(archive.read("OEBPS/content.opf"))
                expected = [value] if label == "provided" else []
                self.assertEqual([element.text for element in opf.findall(publisher_tag)], expected)

    def test_cover_and_image(self):
        cover = self.path("cover.png")
        with open(cover, "wb") as f:
            f.write(PNG)
        imgdir = self.path("images")
        os.makedirs(imgdir)
        with open(os.path.join(imgdir, "art.png"), "wb") as f:
            f.write(PNG)
        book = sample_book()
        book["chapters"][0]["images"] = ["art.png"]
        out = self.path("covered.epub")
        epub.build(book, out, cover=cover, images_dir=imgdir)
        ok, problems = epub.validate(out)
        self.assertTrue(ok, problems)
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertIn("OEBPS/images/cover.png", names)
            self.assertIn("OEBPS/images/art.png", names)
            opf = z.read("OEBPS/content.opf").decode()
            self.assertIn('properties="cover-image"', opf)

    def test_no_fonts_still_valid(self):
        old = epub.DEFAULT_FONT_DIRS
        epub.DEFAULT_FONT_DIRS = []
        try:
            out = self.path("nofont.epub")
            epub.build(sample_book(), out, font_dir=self.path("nothing"))
            ok, problems = epub.validate(out)
            self.assertTrue(ok, problems)
            with zipfile.ZipFile(out) as z:
                self.assertFalse(any(n.startswith("OEBPS/fonts/") for n in z.namelist()))
        finally:
            epub.DEFAULT_FONT_DIRS = old

    def test_validate_catches_broken_file(self):
        out = self.path("broken.epub")
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
            z.writestr("META-INF/container.xml", "<container/>")
            z.writestr("OEBPS/content.opf", "<package><broken></package>")
        ok, problems = epub.validate(out)
        self.assertFalse(ok)
        self.assertTrue(any("XML error" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
