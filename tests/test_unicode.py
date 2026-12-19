import unittest

from base import ROOT  # noqa: F401
from booklib import unicode_bn as U


class UnicodeTests(unittest.TestCase):
    def test_nfc_composes_ya_with_nukta(self):
        decomposed = "\u09af\u09bc"
        self.assertEqual(U.normalize(decomposed), "\u09df")

    def test_zwj_removed_and_danda_spacing(self):
        self.assertEqual(U.normalize("বই\u200d  ,  ভালো"), "বই, ভালো")

    def test_devanagari_digits_converted(self):
        self.assertEqual(U.normalize("১৯৯৫"), "১৯৯৫")
        self.assertEqual(U.normalize("१२३"), "১২৩")

    def test_tokens(self):
        self.assertEqual([t for t, _, _ in U.word_tokens("বই, ভালো। ১২৩")],
                         ["বই", "ভালো", "১২৩"])

    def test_strip_punct(self):
        self.assertEqual(U.strip_punct("‘বই,’"), ("বই", "‘", ",’"))

    def test_dictionary_key_drops_joiners(self):
        self.assertEqual(U.dictionary_key("বই\u200c"), "বই")
        self.assertEqual(U.dictionary_key("..."), "")

    def test_smart_quotes(self):
        self.assertEqual(U.smart_quotes('"বই" ও \'ভালো\''), "“বই” ও ‘ভালো’")

    def test_page_numbers(self):
        for s in ("১২", " 45 ", "iv", "-৭-"):
            self.assertTrue(U.page_number_like(s), s)
        self.assertFalse(U.page_number_like("ভলিউম ৩৪"))

    def test_confidence_map_symmetric(self):
        conf = U.confusion_map()
        self.assertIn("স", conf["শ"])
        self.assertIn("শ", conf["স"])

    def test_aa_e_matra_confusion_without_ba_ra(self):
        # Issue #4: রেসটির read by Tesseract as রাসটির is a া/ে matra swap.
        conf = U.confusion_map()
        self.assertIn("ে", conf["া"])
        self.assertIn("া", conf["ে"])
        # ব/র must not be offered: as initials both form common words, and
        # the swap turned রাসটির into the unrelated বাসটির.
        self.assertNotIn("ব", conf.get("র", set()))
        self.assertNotIn("র", conf.get("ব", set()))

    def test_bounded_edit_distance(self):
        self.assertEqual(U.bounded_edit_distance("বই", "বই"), 0)
        self.assertEqual(U.bounded_edit_distance("বই", "বইটি"), 2)
        self.assertEqual(U.bounded_edit_distance("বই", "ঘরঘরঘর", 1), 2)


if __name__ == "__main__":
    unittest.main()
