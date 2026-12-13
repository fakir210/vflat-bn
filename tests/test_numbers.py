import unittest

from base import ROOT  # noqa: F401
from booklib import numbers


class NumberTests(unittest.TestCase):
    def test_lakh_crore_words(self):
        self.assertEqual(numbers.bangla_words(125000), "এক লক্ষ পঁচিশ হাজার")
        self.assertEqual(numbers.bangla_words(10000000), "এক কোটি")
        self.assertEqual(numbers.bangla_words(100), "একশত")
        self.assertEqual(numbers.bangla_words(0), "শূন্য")
        self.assertEqual(numbers.bangla_words(3.14), "তিন দশমিক এক চার")
        self.assertEqual(numbers.bangla_words(-5), "ঋণাত্মক পাঁচ")

    def test_digit_conversion(self):
        self.assertEqual(numbers.to_bengali_digits("1995"), "১৯৯৫")
        self.assertEqual(numbers.to_latin_digits("১৯৯৫"), "1995")

    def test_normalize_modes(self):
        src = "সাল 1995, দাম ১২৩ টাকা।"
        self.assertEqual(numbers.normalize_digits(src, "bengali"), "সাল ১৯৯৫, দাম ১২৩ টাকা।")
        self.assertEqual(numbers.normalize_digits(src, "latin"), "সাল 1995, দাম 123 টাকা।")
        self.assertEqual(numbers.normalize_digits(src, "keep"), src)

    def test_urls_and_identifiers_untouched(self):
        src = "https://example.com/2024/x?id=42 এবং B4 পৃষ্ঠা"
        self.assertEqual(numbers.normalize_digits(src, "bengali"), src)

    def test_mixed_scripts_detected(self):
        self.assertEqual(list(numbers.mixed_digit_scripts("১2৩")), ["১2৩"])
        self.assertEqual(list(numbers.mixed_digit_scripts("১২৩")), [])


if __name__ == "__main__":
    unittest.main()
