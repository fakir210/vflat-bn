"""Load Bengali dictionaries in the shapes people actually have them.

Supported inputs (auto-detected):
  * Hunspell  .dic (+ sibling .aff)  -- affixes expanded into real word forms
  * plain text, one word per line, optionally "word<TAB>frequency"
  * CSV/TSV  word[,frequency]  (header optional)
  * JSON  {"word": freq, ...} or [{"word": ..., "freq": ...}] or ["word", ...]
  * StarDict .ifo + .idx + .dict or .dict.dz  -- word membership
  * plain text and JSON may be gzipped

A 1,000,000-word list loads in a few seconds and stays a couple of hundred
megabytes; lookups are O(1) hash membership tests.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import unicodedata
from contextlib import contextmanager

from .unicode_bn import dictionary_key

_WS = re.compile(r"\s+")


def _open_text(path: str):
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8-sig", errors="replace")


def _to_int(value) -> int:
    try:
        return max(0, int(float(str(value).strip().replace(",", ""))))
    except (TypeError, ValueError):
        return 0


class Lexicon:
    """word -> frequency (0 when the source has no frequencies)."""

    def __init__(self, words=None, source="unknown"):
        self.words = words if words is not None else {}
        self.source = source
        self.has_frequency = any(v for v in self.words.values())

    def __len__(self):
        return len(self.words)

    def __contains__(self, word: str) -> bool:
        return dictionary_key(word) in self.words

    def freq(self, word: str) -> int:
        return self.words.get(dictionary_key(word), 0)

    def add(self, word: str, freq: int = 0):
        key = dictionary_key(word)
        if key:
            freq = max(0, int(freq))
            self.words[key] = max(self.words.get(key, 0), freq)
            if freq > 0:
                self.has_frequency = True

    def merge_frequencies(self, counts: dict):
        """Add or raise frequencies from an external corpus count table."""
        added = 0
        for word, count in counts.items():
            key = dictionary_key(word)
            if not key:
                continue
            count = int(count)
            if count > 0 and count > self.words.get(key, 0):
                if key not in self.words:
                    added += 1
                self.words[key] = count
        if counts:
            self.has_frequency = True
        return added

    def summary(self) -> str:
        kind = "with frequencies" if self.has_frequency else "validity only"
        return f"{len(self.words):,} words ({kind}) from {self.source}"


def _strip_bom(s: str) -> str:
    return s.lstrip("\ufeff")


def load(path: str, expand_affixes: bool = True, limit: int = 8_000_000) -> Lexicon:
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    lower = path.lower()
    if lower.endswith(".ifo"):
        return _load_stardict(path, limit)
    if lower.endswith(".dic"):
        lex = _load_hunspell(path, expand_affixes, limit)
    elif lower.endswith(".json") or lower.endswith(".json.gz"):
        lex = _load_json(path)
    elif lower.endswith(".csv") or lower.endswith(".tsv"):
        lex = _load_delimited(path)
    else:
        lex = _load_plain(path)
    lex.source = os.path.basename(path)
    return lex


def _load_plain(path: str) -> Lexicon:
    words = {}
    dup = 0
    with _open_text(path) as f:
        for line in f:
            line = _strip_bom(line).strip()
            if not line or line.startswith("#"):
                continue
            parts = _WS.split(line)
            if len(parts) >= 2 and parts[-1].replace(",", "").isdigit():
                key = dictionary_key(parts[0])
                freq = _to_int(parts[-1])
            else:
                key = dictionary_key(line)
                freq = 0
            if not key:
                continue
            if key in words:
                dup += 1
                words[key] = max(words[key], freq)
            else:
                words[key] = freq
    if dup and len(words):
        print(f"  dictionary: merged {dup:,} duplicate entries", file=sys.stderr)
    return Lexicon(words, path)


def _load_delimited(path: str) -> Lexicon:
    words = {}
    with _open_text(path) as f:
        sample = f.read(8192)
        f.seek(0)
        delimiter = "\t" if "\t" in sample else ","
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            delimiter = dialect.delimiter
        except csv.Error:
            pass
        reader = csv.reader(f, delimiter=delimiter)
        for i, row in enumerate(reader):
            if not row:
                continue
            first = _strip_bom(row[0]).strip()
            if i == 0 and first.lower() in ("word", "words", "শব্দ", "form", "lemma"):
                continue
            freq = 0
            if len(row) > 1:
                for cell in row[1:]:
                    if str(cell).strip().replace(",", "").isdigit():
                        freq = _to_int(cell)
                        break
            key = dictionary_key(first)
            if key:
                words[key] = max(words.get(key, 0), freq)
    return Lexicon(words, path)


def _load_json(path: str) -> Lexicon:
    with _open_text(path) as f:
        data = json.load(f)
    words = {}
    if isinstance(data, dict):
        for k, v in data.items():
            key = dictionary_key(str(k))
            if key:
                words[key] = _to_int(v) if not isinstance(v, bool) else 0
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, str):
                key = dictionary_key(item)
                if key:
                    words[key] = 0
            elif isinstance(item, dict):
                w = item.get("word") or item.get("form") or item.get("lemma")
                if w:
                    key = dictionary_key(str(w))
                    if key:
                        words[key] = _to_int(item.get("freq") or item.get("frequency") or 0)
    return Lexicon(words, path)


# --------------------------------------------------------------------------
# StarDict .ifo / .idx / .dict[.dz]
# --------------------------------------------------------------------------

@contextmanager
def _stardict_body(base):
    plain = base + ".dict"
    if os.path.isfile(plain):
        with open(plain, "rb") as source:
            yield source
    else:
        # dictzip is gzip-compatible. One pass to a temporary file keeps
        # indexing efficient even when entry offsets are not sorted.
        with gzip.open(plain + ".dz", "rb") as source, tempfile.TemporaryFile() as decoded:
            shutil.copyfileobj(source, decoded)
            yield decoded


def _stardict_first_text(payload, sequence):
    """Return the first supported textual field from one definition."""
    if sequence:
        if sequence[0] not in "mlgt":
            return ""
        if len(sequence) == 1:
            # The last (here only) field has no required terminator.
            return payload.rstrip(b"\0").decode("utf-8")
    else:
        # With no common sequence, each entry starts with its own type.
        if not payload or payload[0] not in b"mlgt":
            return ""
        payload = payload[1:]
    field, separator, _ = payload.partition(b"\0")
    return field.decode("utf-8") if separator else ""


def _load_stardict(path, limit):
    meta = {}
    with open(path, encoding="utf-8-sig") as source:
        for line in source:
            key, separator, value = line.partition("=")
            if separator:
                meta[key.strip()] = value.strip()
    try:
        word_count = int(meta.get("wordcount", ""))
    except ValueError:
        raise ValueError("Missing or invalid StarDict wordcount") from None
    if word_count < 0:
        raise ValueError("StarDict wordcount must be non-negative")
    if meta.get("idxoffsetbits", "32") != "32":
        raise ValueError("StarDict requires 32-bit index offsets")
    sequence = meta.get("sametypesequence", "")
    lex = Lexicon(source=meta.get("bookname") or os.path.basename(path))
    base = os.path.splitext(path)[0]
    with open(base + ".idx", "rb") as source:
        index = source.read()

    with _stardict_body(base) as body:
        body_size = body.seek(0, os.SEEK_END)
        start = 0
        for _ in range(word_count):
            if len(lex) >= limit:
                break
            end = index.find(b"\0", start)
            if end < 0 or end + 9 > len(index):
                break
            offset, size = struct.unpack_from(">II", index, end + 1)
            spelling = index[start:end]
            start = end + 9
            if not spelling or not size or offset + size > body_size:
                continue
            body.seek(offset)
            try:
                word = spelling.decode("utf-8")
                definition = _stardict_first_text(body.read(size), sequence)
            except UnicodeDecodeError:
                continue
            if definition.strip():
                # The format describes definitions rather than frequencies.
                lex.add(word)
    return lex


# --------------------------------------------------------------------------
# Hunspell .dic / .aff
# --------------------------------------------------------------------------

def _parse_aff(path: str):
    """Return (prefix_rules, suffix_rules, crossproduct_flags).

    Each rule is (flag, strip, add, condition). ``cross`` is the set of flags
    whose SFX/PFX header said Y (may combine).
    """
    prefixes, suffixes, cross = [], [], set()
    if not os.path.exists(path):
        return prefixes, suffixes, cross
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        lines = f.read().splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^(SFX|PFX)\s+(\S+)\s+([YN])\s+(\d+)\s*$", line)
        if not m:
            continue
        kind, flag, yn, count = m.groups()
        count = int(count)
        if yn == "Y":
            cross.add(flag)
        for _ in range(count):
            if i >= len(lines):
                break
            rline = lines[i].strip()
            i += 1
            parts = rline.split()
            if len(parts) < 4 or parts[0] not in ("SFX", "PFX"):
                continue
            try:
                # parts[1]=flag parts[2]=strip parts[3]=add parts[4]=condition
                strip = "" if parts[2] == "0" else parts[2]
                add = "" if parts[3] == "0" else parts[3]
                cond = parts[4] if len(parts) > 4 else "."
                if cond == ".":
                    cond = None
            except IndexError:
                continue
            rule = (flag, strip, add, cond)
            (suffixes if kind == "SFX" else prefixes).append(rule)
    return prefixes, suffixes, cross


def _apply_rule(stem: str, rule, is_suffix: bool):
    _, strip, add, cond = rule
    if cond:
        pattern = ("(?:" + cond + ")$") if is_suffix else ("^(?:" + cond + ")")
        if not re.search(pattern, stem):
            return None
    if is_suffix:
        if strip and not stem.endswith(strip):
            return None
        base = stem[: len(stem) - len(strip)] if strip else stem
        return base + add
    if strip and not stem.startswith(strip):
        return None
    base = stem[len(strip):] if strip else stem
    return add + base


def _load_hunspell(path: str, expand_affixes: bool, limit: int) -> Lexicon:
    aff_path = os.path.splitext(path)[0] + ".aff"
    prefixes, suffixes, cross = _parse_aff(aff_path)
    if aff_path and os.path.exists(aff_path) and not expand_affixes:
        prefixes, suffixes = [], []
    words = {}
    # flag -> rules, so each stem only tries the rules it declares
    sfx_by_flag, pfx_by_flag = {}, {}
    for r in suffixes:
        sfx_by_flag.setdefault(r[0], []).append(r)
    for r in prefixes:
        pfx_by_flag.setdefault(r[0], []).append(r)

    expanded = 0
    with _open_text(path) as f:
        first_line = True
        for line in f:
            line = _strip_bom(line).rstrip("\n")
            if not line.strip():
                continue
            if first_line and line.strip().isdigit():
                first_line = False
                continue
            first_line = False
            entry = line.strip()
            if entry.startswith("#"):
                continue
            stem, _, flags = entry.partition("/")
            stem = stem.strip()
            key = dictionary_key(stem)
            if not key:
                continue
            words[key] = max(words.get(key, 0), 0)
            if not flags:
                continue
            flag_chars = list(flags)
            for flag in flag_chars:
                for rule in sfx_by_flag.get(flag, []):
                    form = _apply_rule(stem, rule, True)
                    if form:
                        fk = dictionary_key(form)
                        if fk:
                            words.setdefault(fk, 0)
                            expanded += 1
                for rule in pfx_by_flag.get(flag, []):
                    form = _apply_rule(stem, rule, False)
                    if form:
                        fk = dictionary_key(form)
                        if fk:
                            words.setdefault(fk, 0)
                            expanded += 1
            if expanded > limit:
                print(f"  affix expansion stopped at {limit:,} forms", file=sys.stderr)
                break
    if expanded:
        print(f"  affixes: {len(suffixes)} suffixes, {len(prefixes)} prefixes "
              f"-> {expanded:,} extra forms", file=sys.stderr)
    return Lexicon(words, path)


def corpus_lexicon(text: str) -> Lexicon:
    """Fallback used when no dictionary is supplied: the book's own vocabulary."""
    from .unicode_bn import word_tokens
    words = {}
    for tok, _, _ in word_tokens(text):
        key = dictionary_key(tok)
        if key and len(key) > 1:
            words[key] = words.get(key, 0) + 1
    return Lexicon(words, "book corpus")
