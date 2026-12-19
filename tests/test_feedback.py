import unittest

from base import TempDirTest
from booklib import feedback, proofread
from booklib.dictionary import Lexicon


class FeedbackTests(TempDirTest):
    def write_tsv(self, name, text):
        path = self.path(name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_header_table(self):
        path = self.write_tsv("fb.tsv",
                              "original\tsuggestion\tapplied\tcorrect\n"
                              "রাসটির\tবাসটির\tyes\tরেসটির\n")
        rows = feedback.load(path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["original"], "রাসটির")
        self.assertEqual(rows[0]["suggestion"], "বাসটির")
        self.assertTrue(rows[0]["applied"])
        self.assertEqual(rows[0]["correct"], "রেসটির")

    def test_headerless_positions(self):
        two = self.write_tsv("two.tsv", "ভুল\tসঠিক\n")
        self.assertEqual(feedback.load(two)[0]["correct"], "সঠিক")
        three = self.write_tsv("three.tsv", "ভুল\tমাঝি\tসঠিক\n")
        self.assertEqual(feedback.load(three)[0]["suggestion"], "মাঝি")
        four = self.write_tsv("four.tsv", "ভুল\tমাঝি\tno\tসঠিক\n")
        self.assertFalse(feedback.load(four)[0]["applied"])

    def test_skips_comments_blank_and_noops(self):
        path = self.write_tsv("fb.tsv",
                              "# a comment\n\nএক\tএক\nদুই\tতিন\n")
        rows = feedback.load(path)
        self.assertEqual([r["original"] for r in rows], ["দুই"])

    def test_overrides_authoritative_even_for_known_word(self):
        lex = Lexicon()
        lex.add("বাসটির", 40)
        lex.add("রাসটির", 3)
        corrector = proofread.Corrector(lex, overrides={"রাসটির": "রেসটির"})
        out, corrections = proofread.correct_paragraph("রাসটির", corrector, 0.9)
        self.assertEqual(out, "রেসটির")
        self.assertEqual(corrections[0]["reason"], "feedback")
        self.assertTrue(corrections[0]["applied"])

    def test_override_replaces_earlier_guess(self):
        lex = Lexicon()
        for w, f in (("বাস", 9000), ("টির", 2000), ("বাসটির", 40), ("রাস", 5)):
            lex.add(w, f)
        word = "রাসটির"
        guess = proofread.correct_paragraph(word, proofread.Corrector(lex), 0.9)
        self.assertNotIn("রেসটির", guess[0])
        fixed = proofread.correct_paragraph(
            word, proofread.Corrector(lex, overrides={"রাসটির": "রেসটির"}), 0.9)
        self.assertEqual(fixed[0], "রেসটির")

    def test_run_threads_overrides(self):
        book = {"chapters": [{"title": "গল্প", "paragraphs": ["রাসটির"]}]}
        lex = Lexicon()
        lex.add("বাসটির", 40)
        lex.add("রাসটির", 3)
        report = proofread.run(book, lex, overrides={"রাসটির": "রেসটির"})
        self.assertEqual(book["chapters"][0]["paragraphs"][0], "রেসটির")
        self.assertEqual(report["applied"], 1)


if __name__ == "__main__":
    unittest.main()
