import unittest

from base import FIX
from booklib import proofread
from booklib import unicode_bn as U
from booklib.dictionary import load


class ProofreadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lex = load(FIX + "/dict.txt")
        cls.corrector = proofread.Corrector(cls.lex)

    def fix(self, text, threshold=0.9):
        return proofread.correct_paragraph(text, self.corrector, threshold)

    def test_confusion_substitution_applied(self):
        out, corrections = self.fix("এটি পরীক্ষামুলক বই।")
        self.assertIn("পরীক্ষামূলক", out)
        self.assertEqual(len(corrections), 1)
        self.assertTrue(corrections[0]["applied"])
        self.assertEqual(corrections[0]["reason"], "confusion")

    def test_nukta_style_confusions(self):
        self.assertIn("শব্দভাণ্ডার", self.fix("শব্দভান্ডার")[0])
        self.assertIn("হয়েছে", self.fix("হযেছে")[0])

    def test_punctuation_preserved(self):
        out, _ = self.fix("হযেছে,")
        self.assertEqual(out, "হয়েছে,")

    def test_split_reported_not_applied(self):
        out, corrections = self.fix("ওরা কাজকরে।")
        self.assertEqual(out, "ওরা কাজকরে।")
        split = [c for c in corrections if c["reason"] == "split"]
        self.assertEqual(split[0]["suggestion"], "কাজ করে")
        self.assertFalse(split[0]["applied"])

    def test_issue4_ras_tir_is_race_not_bus(self):
        # Issue #4: Tesseract output রাসটির in "বিরক্ত হয়ে গেছে রাসটির ওপর"
        # was repaired to বাসটির (applied, 0.91); it should be রেসটির (a race).
        # The attested OCR error is the া/ে matra, not a ব/র initial swap, so
        # রেসটির is generated and বাসটির is not offered even when both words
        # are in the dictionary.
        from booklib.dictionary import Lexicon
        lex = Lexicon()
        for word in ("বিরক্ত", "হয়ে", "গেছে", "ওপর", "বাসটির", "রেসটির"):
            lex.add(word)
        out, corrections = proofread.correct_paragraph(
            "বিরক্ত হয়ে গেছে রাসটির ওপর", proofread.Corrector(lex), 0.9)
        self.assertEqual(out, "বিরক্ত হয়ে গেছে রেসটির ওপর")
        self.assertEqual(len(corrections), 1)
        self.assertEqual(corrections[0]["original"], "রাসটির")
        self.assertEqual(corrections[0]["suggestion"], "রেসটির")
        self.assertNotEqual(corrections[0]["suggestion"], "বাসটির")
        self.assertTrue(corrections[0]["applied"])
        self.assertEqual(corrections[0]["reason"], "confusion")

    def test_known_word_untouched(self):
        out, corrections = self.fix("এটি একটি বই।")
        self.assertEqual(out, "এটি একটি বই।")
        self.assertEqual(corrections, [])

    def test_keep_list(self):
        corrector = proofread.Corrector(self.lex, keep=["হযেছে"])
        out, corrections = proofread.correct_paragraph("হযেছে", corrector, 0.9)
        self.assertEqual(out, "হযেছে")
        self.assertEqual(corrections, [])

    def test_low_threshold_does_not_apply_splits(self):
        out, _ = self.fix("কাজকরে", threshold=0.1)
        self.assertEqual(out, "কাজকরে")

    def test_frequency_marks_in_dictionary_variant(self):
        from booklib.dictionary import Lexicon
        lex = Lexicon()
        for word, freq in (("হযেছে", 0), ("হয়েছে", 500), ("কাজকরে", 0),
                           ("বই", 1000), ("শব্দভান্ডার", 0), ("শব্দভাণ্ডার", 300)):
            lex.add(word, freq)
        out, corrections = proofread.correct_paragraph("হযেছে", proofread.Corrector(lex), 0.9)
        self.assertEqual(out, U.normalize("হয়েছে"))
        self.assertTrue(corrections[0]["applied"])
        self.assertTrue(corrections[0]["reason"].startswith("variant-"))
        # a genuinely common word is never touched
        out, corrections = proofread.correct_paragraph("বই", proofread.Corrector(lex), 0.9)
        self.assertEqual((out, corrections), ("বই", []))
        # opt out
        off = proofread.Corrector(lex, variants=False)
        out, corrections = proofread.correct_paragraph("হযেছে", off, 0.9)
        self.assertEqual((out, corrections), ("হযেছে", []))

    def test_variant_needs_frequencies(self):
        from booklib.dictionary import Lexicon
        lex = Lexicon()
        lex.add("হযেছে")
        lex.add("হয়েছে")
        out, corrections = proofread.correct_paragraph("হযেছে", proofread.Corrector(lex), 0.9)
        self.assertEqual((out, corrections), ("হযেছে", []))

    def test_digits_are_never_corrected(self):
        from booklib.dictionary import Lexicon
        lex = Lexicon()
        for w in ("১০", "১৭", "২৮", "৭০", "৭১", "৮২"):
            lex.add(w, 500)
        out, corrections = proofread.correct_paragraph("৭০ ৭১ ৮২ ২০২৪", proofread.Corrector(lex), 0.9)
        self.assertEqual(out, "৭০ ৭১ ৮২ ২০২৪")
        self.assertEqual(corrections, [])

    def test_run_marks_applied_and_writes(self):
        book = {"chapters": [{"title": "গল্প", "paragraphs": ["এটি পরীক্ষামুলক বই।",
                                                              "ওরা কাজকরে।"]}]}
        report = proofread.run(book, self.lex, apply=True)
        self.assertIn("পরীক্ষামূলক", book["chapters"][0]["paragraphs"][0])
        self.assertIn("কাজকরে", book["chapters"][0]["paragraphs"][1])
        self.assertEqual(report["applied"], 1)
        self.assertEqual(report["tokens_flagged"], 2)

    def test_audit(self):
        book = {"chapters": [{"title": "গল্প", "paragraphs": [
            "এখানে | আছে।", "বই বই।", "“খোলা উদ্ধৃতি।", "১2৩ ও ৪৫৬।"]}]}
        issues = proofread.audit(book)
        problems = {p for issue in issues for p in issue["problems"]}
        self.assertIn("stray '|'", problems)
        self.assertIn("duplicated word", problems)
        self.assertIn("unbalanced quotes", problems)
        self.assertIn("mixed digit scripts", problems)


if __name__ == "__main__":
    unittest.main()
