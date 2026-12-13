"""Mine word frequencies from public-domain Bengali EPUBs.

The MinhasKamal word list has no usable frequencies (its frequency file is
romanised), so corrections are ranked by occurrence counts mined from real
Bengali books.  eedeidk/bongboi publishes out-of-copyright Bengali EPUBs:

  python3 pipeline.py fetch-corpus --out corpus --limit 25

Then proofread with the resulting frequency table:

  python3 pipeline.py proofread --book work/book.json \
      --dict dict/BengaliWordList_439.txt --freq dict/frequency.tsv
"""
from __future__ import annotations

import html
import io
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter

from .unicode_bn import dictionary_key, word_tokens

API = "https://api.github.com/repos/eedeidk/bongboi/git/trees/main?recursive=1"
RAW = "https://raw.githubusercontent.com/eedeidk/bongboi/main/"
TEXT_EXTS = (".xhtml", ".html", ".htm", ".xml")
SKIP_HINTS = ("nav", "toc", "cover", "titlepage", "colophon", "copyright")


def _fetch(url: str, timeout=120) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "vflat-bn/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_epubs(out_dir: str, limit: int = 25, force: bool = False):
    os.makedirs(out_dir, exist_ok=True)
    print("listing eedeidk/bongboi ...")
    try:
        tree = json.loads(_fetch(API).decode("utf-8"))
    except Exception as exc:
        raise SystemExit(
            f"could not list the corpus ({exc}). Clone it instead:\n"
            "  git clone --depth 1 https://github.com/eedeidk/bongboi corpus"
        )
    paths = [item["path"] for item in tree.get("tree", [])
             if item.get("type") == "blob" and item["path"].lower().endswith(".epub")]
    if not paths:
        raise SystemExit("no EPUBs found in the repository tree")
    paths = paths[:limit]
    print(f"downloading {len(paths)} EPUB(s) ...")
    saved = []
    for i, path in enumerate(paths, 1):
        name = os.path.basename(path)
        target = os.path.join(out_dir, name)
        if os.path.exists(target) and not force:
            saved.append(target)
            continue
        url = RAW + urllib.parse.quote(path, safe="/")
        try:
            data = _fetch(url, timeout=180)
        except Exception as exc:
            print(f"  [{i}/{len(paths)}] failed {name}: {exc}", file=sys.stderr)
            continue
        with open(target, "wb") as f:
            f.write(data)
        saved.append(target)
        print(f"  [{i}/{len(paths)}] {name} ({len(data):,} bytes)")
    return saved


def _epub_text(path: str) -> str:
    chunks = []
    try:
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                low = name.lower()
                if not low.endswith(TEXT_EXTS):
                    continue
                if any(h in os.path.basename(low) for h in SKIP_HINTS):
                    continue
                raw = z.read(name)
                try:
                    root = ET.fromstring(raw)
                    text = " ".join(root.itertext())
                except ET.ParseError:
                    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw.decode("utf-8", "replace"))
                    text = re.sub(r"(?s)<[^>]+>", " ", text)
                    text = html.unescape(text)
                chunks.append(text)
    except (zipfile.BadZipFile, OSError) as exc:
        print(f"  skip {os.path.basename(path)}: {exc}", file=sys.stderr)
    return unicodedata.normalize("NFC", " ".join(chunks))


def mine(epub_paths, out_tsv: str, min_length: int = 2):
    counts = Counter()
    for i, path in enumerate(epub_paths, 1):
        text = _epub_text(path)
        n = 0
        for token, _, _ in word_tokens(text):
            key = dictionary_key(token)
            if key and len(key) >= min_length:
                counts[key] += 1
                n += 1
        print(f"  [{i}/{len(epub_paths)}] {os.path.basename(path)}: {n:,} tokens")
    os.makedirs(os.path.dirname(os.path.abspath(out_tsv)) or ".", exist_ok=True)
    with open(out_tsv, "w", encoding="utf-8") as f:
        for word, count in counts.most_common():
            f.write(f"{word}\t{count}\n")
    print(f"wrote {out_tsv}: {len(counts):,} distinct words, {sum(counts.values()):,} tokens")
    return out_tsv


def load_counts(path: str):
    """Read a word<TAB>count (or count<TAB>word) file into a dict."""
    counts = {}
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split("\t") if "\t" in line else line.rsplit(None, 1)
            if len(parts) != 2:
                continue
            a, b = parts[0].strip(), parts[1].strip()
            if b.replace(",", "").isdigit():
                word, count = a, int(b.replace(",", ""))
            elif a.replace(",", "").isdigit():
                word, count = b, int(a.replace(",", ""))
            else:
                continue
            key = dictionary_key(word)
            if key:
                counts[key] = counts.get(key, 0) + count
    return counts