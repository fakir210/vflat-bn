import gzip
import json
import os
import struct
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

    def _write_stardict(self, entries, *, sequence="", compressed=False):
        base = self.path("sample")
        with open(base + ".ifo", "w", encoding="utf-8") as f:
            f.write("StarDict's dict ifo file\nversion=2.4.2\nbookname=Sample Bengali\n")
            f.write(f"wordcount={len(entries)}\n")
            if sequence:
                f.write(f"sametypesequence={sequence}\n")
        offset = 0
        with open(base + ".idx", "wb") as index:
            for word, definition in entries:
                index.write(word.encode("utf-8") + b"\0")
                index.write(struct.pack(">II", offset, len(definition)))
                offset += len(definition)
        opener, suffix = (gzip.open, ".dict.dz") if compressed else (open, ".dict")
        with opener(base + suffix, "wb") as body:
            for _, definition in entries:
                body.write(definition)
        return base + ".ifo"

    def test_stardict_plain_single_type_has_membership_without_frequency(self):
        path = self._write_stardict([("বই", b"book"), ("ঘর", b"room")], sequence="m")
        lex = dictionary.load(path)
        self.assertEqual(lex.source, "Sample Bengali")
        self.assertEqual(len(lex), 2)
        self.assertIn("বই", lex)
        self.assertIn("ঘর", lex)
        self.assertEqual(lex.freq("বই"), 0)
        self.assertFalse(lex.has_frequency)
        self.assertEqual(len(dictionary.load(path, limit=1)), 1)

    def test_stardict_dictzip_multiple_fields_and_incomplete_entry(self):
        path = self._write_stardict(
            [("আলো", b"<b>light</b>\0phonetic"), ("নদী", b"missing separator"),
             ("কলম", b"pen\0phonetic")],
            sequence="gt",
            compressed=True,
        )
        lex = dictionary.load(path)
        self.assertEqual(len(lex), 2)
        self.assertIn("আলো", lex)
        self.assertIn("কলম", lex)
        self.assertNotIn("নদী", lex)

    def test_stardict_reads_the_type_from_entries_without_common_sequence(self):
        path = self._write_stardict([("নাম", b"lname\0"), ("ধ্বনি", b"tsound\0")])
        lex = dictionary.load(path)
        self.assertIn("নাম", lex)
        self.assertIn("ধ্বনি", lex)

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
