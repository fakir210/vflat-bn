import json
import os
import unittest

from base import TempDirTest
from booklib import dictionary


class DictionaryTests(TempDirTest):
    def test_plain_with_frequency(self):
        path = self.path("words.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("বই\t120\nঘর\n# comment\n\n")
        lex = dictionary.load(path)
        self.assertIn("বই", lex)
        self.assertEqual(lex.freq("বই"), 120)
        self.assertEqual(lex.freq("ঘর"), 0)
        self.assertTrue(lex.has_frequency)

    def test_csv(self):
        path = self.path("words.csv")
        with open(path, "w", encoding="utf-8") as f:
            f.write("word,freq\nবই,50\nভালো,7\n")
        lex = dictionary.load(path)
        self.assertEqual(lex.freq("বই"), 50)
        self.assertEqual(lex.freq("ভালো"), 7)

    def test_json_dict_and_list(self):
        p1 = self.path("a.json")
        with open(p1, "w", encoding="utf-8") as f:
            json.dump({"বই": 9, "ঘর": 1}, f, ensure_ascii=False)
        self.assertEqual(dictionary.load(p1).freq("বই"), 9)
        p2 = self.path("b.json")
        with open(p2, "w", encoding="utf-8") as f:
            json.dump([{"word": "বই", "freq": 3}], f, ensure_ascii=False)
        self.assertEqual(dictionary.load(p2).freq("বই"), 3)

    def test_hunspell_affix_expansion(self):
        dic = self.path("bn.dic")
        aff = self.path("bn.aff")
        with open(dic, "w", encoding="utf-8") as f:
            f.write("2\nঘর/S\nবই/S\n")
        with open(aff, "w", encoding="utf-8") as f:
            f.write("SET UTF-8\nSFX S Y 1\nSFX S 0 ের [^্] .\n")
        lex = dictionary.load(dic)
        self.assertIn("ঘর", lex)
        self.assertIn("ঘরের", lex)
        self.assertIn("বইের", lex)

    def test_merge_frequencies(self):
        path = self.path("words.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("বই\n")
        lex = dictionary.load(path)
        self.assertFalse(lex.has_frequency)
        added = lex.merge_frequencies({"বই": 10, "নতুন": 2})
        self.assertTrue(lex.has_frequency)
        self.assertEqual(added, 1)
        self.assertEqual(lex.freq("বই"), 10)


if __name__ == "__main__":
    unittest.main()
