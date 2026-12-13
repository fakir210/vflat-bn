import json
import os
import subprocess
import sys
import unittest

from base import FIX, ROOT, TempDirTest
from booklib import epub


class CliEndToEnd(TempDirTest):
    def run_cli(self, *args):
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "pipeline.py")] + list(args),
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0,
                         f"command failed: {args}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        return proc

    def test_full_pipeline(self):
        pages = self.path("pages")
        book = self.path("book.json")
        work = self.path("work")
        out = self.path("out.epub")

        self.run_cli("vflat", "--input", os.path.join(FIX, "vflat"), "--out", pages)
        self.run_cli("assemble", "--pages", pages, "--toc", os.path.join(FIX, "toc.txt"),
                     "--title", "পরীক্ষা বই", "--author", "লেখক", "--out", book)

        with open(book, encoding="utf-8") as f:
            assembled = json.load(f)
        self.assertEqual([c["title"] for c in assembled["chapters"]],
                         ["প্রথম অধ্যায়", "দ্বিতীয় অধ্যায়"])
        flat = " ".join(p for c in assembled["chapters"] for p in c["paragraphs"])
        self.assertNotIn("তিন গোয়েন্দা", flat)
        self.assertIn("পরীক্ষামুলক", flat)  # not fixed yet

        proc = self.run_cli("proofread", "--book", book,
                            "--dict", os.path.join(FIX, "dict.txt"), "--out-dir", work)
        self.assertIn("applied 3", proc.stdout)

        proofed_path = os.path.join(work, "book.proofed.json")
        with open(proofed_path, encoding="utf-8") as f:
            proofed = json.load(f)
        text = " ".join(p for c in proofed["chapters"] for p in c["paragraphs"])
        self.assertIn("পরীক্ষামূলক", text)
        self.assertIn("শব্দভাণ্ডার", text)
        self.assertIn("হয়েছে", text)
        self.assertIn("কাজকরে", text)  # split is reviewed, not auto-applied
        with open(os.path.join(work, "proofreading.tsv"), encoding="utf-8") as f:
            review = f.read()
        self.assertIn("কাজ করে", review)

        self.run_cli("build", "--book", proofed_path, "-o", out)
        ok, problems = epub.validate(out)
        self.assertTrue(ok, problems)
        self.assertGreater(os.path.getsize(out), 1000)

    def test_doctor(self):
        proc = self.run_cli("doctor")
        self.assertIn("vflat-bn", proc.stdout)


if __name__ == "__main__":
    unittest.main()
