#!/usr/bin/env python3
"""Bengali scan -> proofread -> EPUB pipeline.

Typical run:

  # 1. OCR (choose one)
  python3 pipeline.py vflat  --input ~/vflat-exports --out work/pages
  python3 pipeline.py ocr    --provider google --input book.pdf --out work/pages

  # 2. Structure + chapters
  python3 pipeline.py assemble --pages work/pages --toc toc.txt \
      --title "বইয়ের নাম" --author "লেখক" --out work/book.json

  # 3. Dictionaries and frequency data (once)
  python3 pipeline.py fetch-dict
  python3 pipeline.py fetch-corpus --out corpus --limit 25

  # 4. Dictionary proofreading
  python3 pipeline.py proofread --book work/book.json \
      --dict dict/BengaliWordList_439.txt --freq dict/frequency.tsv

  # 5. EPUB
  python3 pipeline.py build --book work/book.proofed.json -o out/book.epub
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from booklib import __version__, adb, corpus, epub, feedback, numbers, proofread, segment  # noqa: E402
from booklib import unicode_bn as U  # noqa: E402
from booklib.dictionary import Lexicon  # noqa: E402
from booklib.dictionary import load as load_dictionary  # noqa: E402
from booklib.providers import base as pbase  # noqa: E402
from booklib.providers import google_vision, tesseract, vflat  # noqa: E402

DICT_URL = "https://raw.githubusercontent.com/MinhasKamal/BengaliDictionary/master/"
DICT_FILES = {
    "439": ("BengaliWordList_439.txt", "~439,000 words"),
    "112": ("BengaliWordList_112.txt", "~112,000 words"),
}


def _read_toc(path):
    if not path:
        return []
    with open(path, "r", encoding="utf-8-sig") as f:
        return [line.strip() for line in f
                if line.strip() and not line.lstrip().startswith("#")]


def _read_lines(path):
    if not path:
        return []
    with open(path, "r", encoding="utf-8-sig") as f:
        return [line.strip() for line in f if line.strip()]


def _load_meta(path):
    if not path:
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _meta_from_args(args):
    meta = _load_meta(getattr(args, "meta", None))
    pairs = {
        "title": "title", "author": "author", "publisher": "publisher",
        "isbn": "isbn", "series": "series", "description": "description",
        "rights": "rights", "language": "language", "subtitle": "subtitle",
    }
    for arg_name, key in pairs.items():
        value = getattr(args, arg_name, None)
        if value:
            meta[key] = value
    if getattr(args, "series_index", None) is not None:
        meta["series_index"] = args.series_index
    colophon = _read_lines(getattr(args, "colophon", None))
    if colophon:
        meta["colophon"] = colophon
    if getattr(args, "cover", None):
        meta["cover"] = args.cover
    if getattr(args, "images_dir", None):
        meta["images_dir"] = args.images_dir
    return meta


def cmd_doctor(args):
    print(f"vflat-bn {__version__}  python {sys.version.split()[0]}")
    adb_path = adb.find_adb()
    print(f"adb:        {adb_path or 'NOT FOUND  (brew install android-platform-tools)'}")
    if adb_path:
        try:
            for d in adb.devices(adb_path):
                print(f"  device:   {d['serial']} {d['state']} {d.get('model', '')}")
        except Exception as exc:
            print(f"  devices:  error: {exc}")
    try:
        import pymupdf  # noqa: F401
        print("pymupdf:    ok (PDF input supported)")
    except ImportError:
        try:
            import fitz  # noqa: F401
            print("pymupdf:    ok (legacy fitz import)")
        except ImportError:
            print("pymupdf:    missing (needed for PDF input: pip install pymupdf)")
    print(f"tesseract:  {shutil.which('tesseract') or 'not found (offline OCR unavailable)'}")
    print(f"fonts:      {epub._find_fonts() or 'not found (EPUB will use reader fonts)'}")
    key = any(os.environ.get(n) for n in
              ("GOOGLE_VISION_API_KEY", "GOOGLE_CLOUD_VISION_KEY", "GOOGLE_API_KEY"))
    print(f"Google key: {'set' if key else 'not set (export GOOGLE_VISION_API_KEY)'}")
    dict_dir = os.path.join(HERE, "dict")
    if os.path.isdir(dict_dir):
        found = [f for f in sorted(os.listdir(dict_dir)) if f.endswith((".txt", ".dic", ".csv", ".json"))]
        print(f"dictionaries: {', '.join(found) if found else 'none yet (pipeline.py fetch-dict)'}")
    else:
        print("dictionaries: none yet (pipeline.py fetch-dict)")


def cmd_pull(args):
    adb.pull(os.path.expanduser(args.dest), serial=args.serial,
             extra_paths=[p for p in (args.path or [])], adb=args.adb)


def cmd_vflat(args):
    vflat.import_path(os.path.expanduser(args.input), os.path.expanduser(args.out),
                      force=args.force)


def cmd_ocr(args):
    out = os.path.expanduser(args.out)
    src = os.path.expanduser(args.input)
    lang = args.lang or ("bn" if args.provider == "google" else "ben")
    if args.provider == "google":
        google_vision.ocr(src, out, api_key=args.api_key, lang=lang,
                          dpi=args.dpi, workers=args.workers, limit=args.limit,
                          force=args.force)
    elif args.provider == "tesseract":
        tesseract.ocr(src, out, lang=lang, psm=args.psm, dpi=args.dpi,
                      tessdata=args.tessdata, force=args.force)
    else:
        raise SystemExit(f"unknown provider {args.provider}")


def cmd_assemble(args):
    pages = pbase.load_pages(os.path.expanduser(args.pages))
    meta = _meta_from_args(args)
    toc = _read_toc(args.toc)
    book = segment.assemble(pages, metadata=meta, toc=toc, mode=args.mode,
                            front_title=args.front_title)
    if args.digits != "keep":
        for ch in book["chapters"]:
            ch["paragraphs"] = [numbers.normalize_digits(p, args.digits)
                                for p in ch["paragraphs"]]
    out = os.path.expanduser(args.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(book, f, ensure_ascii=False, indent=1)
    print(f"{len(book['chapters'])} chapters, "
          f"{sum(len(c['paragraphs']) for c in book['chapters'])} paragraphs -> {out}")
    for ch in book["chapters"]:
        print(f"  {ch['title']}: {len(ch['paragraphs'])} paragraphs "
              f"(pages {ch.get('page_start')}-{ch.get('page_end')})")
    for warning in book.get("warnings", []):
        print(f"  ! {warning}")


def cmd_proofread(args):
    book_path = os.path.expanduser(args.book)
    with open(book_path, "r", encoding="utf-8") as f:
        book = json.load(f)
    out_dir = os.path.expanduser(args.out_dir or os.path.dirname(book_path) or ".")
    os.makedirs(out_dir, exist_ok=True)

    keep = _read_lines(args.keep)
    overrides = None
    if args.feedback:
        rows = feedback.load(os.path.expanduser(args.feedback))
        overrides = feedback.overrides(rows)
        print(f"feedback: {len(rows)} row(s), {len(overrides)} override(s) from {args.feedback}")
    if args.dict:
        lex = load_dictionary(os.path.expanduser(args.dict),
                              expand_affixes=not args.no_affixes)
        print(f"dictionary: {lex.summary()}")
    elif args.freq:
        lex = Lexicon(corpus.load_counts(os.path.expanduser(args.freq)), "frequency table")
        print(f"dictionary: {lex.summary()} (corpus only)")
    else:
        print("no --dict or --freq supplied: only structural audit will run")
        lex = None

    if lex is not None and args.freq:
        counts = corpus.load_counts(os.path.expanduser(args.freq))
        added = lex.merge_frequencies(counts)
        print(f"frequencies: {len(counts):,} words from {args.freq} "
              f"({added:,} new words)")
    if lex is not None and not lex.has_frequency:
        print("  no frequencies available; single-confusion repairs "
              "are applied, structural ones are only reported")

    if lex is None:
        report = {"dictionary": "none", "tokens_flagged": 0, "applied": 0,
                  "paragraphs_changed": 0, "by_kind": {}, "corrections": []}
    else:
        report = proofread.run(book, lex, min_confidence=args.min_confidence,
                               keep=keep, apply=not args.no_apply,
                               variants=not args.no_variants, overrides=overrides)

    issues = proofread.audit(book)
    proofread.write_review(report, os.path.join(out_dir, "proofreading.tsv"))
    proofread.write_summary(report, os.path.join(out_dir, "proofreading.md"))
    proofread.write_corrections(report, os.path.join(out_dir, "corrections.json"))
    with open(os.path.join(out_dir, "audit.tsv"), "w", encoding="utf-8") as f:
        f.write("chapter\tparagraph\tproblems\ttext\n")
        for issue in issues:
            f.write(f"{issue['chapter']}\t{issue['paragraph_index']}\t"
                    f"{'|'.join(issue['problems'])}\t{issue['text']}\n")

    out_book = os.path.join(out_dir, "book.proofed.json")
    with open(out_book, "w", encoding="utf-8") as f:
        json.dump(book, f, ensure_ascii=False, indent=1)

    print(f"flagged {report['tokens_flagged']} tokens, applied {report['applied']}, "
          f"changed {report['paragraphs_changed']} paragraphs")
    print(f"  review:      {os.path.join(out_dir, 'proofreading.tsv')}")
    print(f"  summary:     {os.path.join(out_dir, 'proofreading.md')}")
    print(f"  corrections: {os.path.join(out_dir, 'corrections.json')}")
    print(f"  audit:       {os.path.join(out_dir, 'audit.tsv')} ({len(issues)} paragraphs)")
    print(f"  book:        {out_book}")


def cmd_build(args):
    book_path = os.path.expanduser(args.book)
    with open(book_path, "r", encoding="utf-8") as f:
        book = json.load(f)
    meta = book.setdefault("metadata", {})
    cover = os.path.expanduser(args.cover or meta.get("cover") or "")
    images_dir = os.path.expanduser(args.images_dir or meta.get("images_dir") or "")
    out = os.path.expanduser(args.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    epub.build(book, out, cover=cover or None, images_dir=images_dir or None,
               font_dir=os.path.expanduser(args.fonts) if args.fonts else None)
    size = os.path.getsize(out)
    print(f"wrote {out} ({size:,} bytes)")
    ok, problems = epub.validate(out)
    if ok:
        print("EPUB structure: valid")
    else:
        print("EPUB structure: PROBLEMS")
        for p in problems:
            print("  -", p)
        if args.strict:
            raise SystemExit(1)


def cmd_run(args):
    pages = pbase.load_pages(os.path.expanduser(args.pages))
    meta = _meta_from_args(args)
    book = segment.assemble(pages, metadata=meta, toc=_read_toc(args.toc), mode=args.mode)
    if args.digits != "keep":
        for ch in book["chapters"]:
            ch["paragraphs"] = [numbers.normalize_digits(p, args.digits)
                                for p in ch["paragraphs"]]
    work = os.path.expanduser(args.work)
    os.makedirs(work, exist_ok=True)
    book_path = os.path.join(work, "book.json")
    with open(book_path, "w", encoding="utf-8") as f:
        json.dump(book, f, ensure_ascii=False, indent=1)
    print(f"assembled {len(book['chapters'])} chapters -> {book_path}")

    if args.dict or args.freq:
        if args.dict:
            lex = load_dictionary(os.path.expanduser(args.dict),
                                  expand_affixes=not args.no_affixes)
        else:
            lex = Lexicon(corpus.load_counts(os.path.expanduser(args.freq)), "frequency table")
        if args.freq:
            lex.merge_frequencies(corpus.load_counts(os.path.expanduser(args.freq)))
        print(f"dictionary: {lex.summary()}")
        overrides = None
        if args.feedback:
            rows = feedback.load(os.path.expanduser(args.feedback))
            overrides = feedback.overrides(rows)
            print(f"feedback: {len(rows)} row(s), {len(overrides)} override(s)")
        report = proofread.run(book, lex, min_confidence=args.min_confidence,
                               keep=_read_lines(args.keep),
                               variants=not args.no_variants, overrides=overrides)
        proofread.write_review(report, os.path.join(work, "proofreading.tsv"))
        proofread.write_summary(report, os.path.join(work, "proofreading.md"))
        proofread.write_corrections(report, os.path.join(work, "corrections.json"))
        print(f"applied {report['applied']} corrections "
              f"({report['tokens_flagged']} flagged)")
        with open(book_path, "w", encoding="utf-8") as f:
            json.dump(book, f, ensure_ascii=False, indent=1)

    out = os.path.expanduser(args.out)
    epub.build(book, out, cover=args.cover, images_dir=args.images_dir,
               font_dir=os.path.expanduser(args.fonts) if args.fonts else None)
    ok, problems = epub.validate(out)
    print(f"wrote {out} ({os.path.getsize(out):,} bytes), "
          f"{'valid' if ok else 'PROBLEMS: ' + '; '.join(problems)}")


def cmd_fetch_corpus(args):
    saved = corpus.fetch_epubs(os.path.expanduser(args.out), limit=args.limit,
                               force=args.force)
    if saved and args.mine:
        corpus.mine(saved, os.path.expanduser(args.freq_out))


def cmd_fetch_dict(args):
    import urllib.request

    name, desc = DICT_FILES[args.which]
    out_dir = os.path.expanduser(args.out)
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, name)
    if os.path.exists(target) and not args.force:
        print(f"already exists: {target} ({os.path.getsize(target):,} bytes)")
        return
    url = DICT_URL + name
    print(f"downloading {name} ({desc}) from MinhasKamal/BengaliDictionary ...")
    tmp = target + ".part"
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    os.replace(tmp, target)
    count = 0
    with open(target, "r", encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            if line.strip():
                count += 1
    print(f"saved {target} ({os.path.getsize(target):,} bytes, {count:,} lines)")
    print("license: GPL-3.0 (Minhas Kamal, BengaliDictionary). "
          "Use it locally; do not redistribute the data without complying with GPL.")


def build_parser():
    p = argparse.ArgumentParser(prog="pipeline.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("doctor", help="check tools, device, fonts, dictionary")
    d.set_defaults(func=cmd_doctor)

    d = sub.add_parser("pull", help="copy vFlat exports from an Android phone over USB")
    d.add_argument("--dest", default="raw/vflat")
    d.add_argument("--serial", default=None)
    d.add_argument("--path", action="append", help="extra on-device folder to scan")
    d.add_argument("--adb", default=None)
    d.set_defaults(func=cmd_pull)

    d = sub.add_parser("vflat", help="import vFlat TXT/DOCX/ZIP exports")
    d.add_argument("--input", required=True)
    d.add_argument("--out", required=True)
    d.add_argument("--force", action="store_true")
    d.set_defaults(func=cmd_vflat)

    d = sub.add_parser("ocr", help="run Google Vision or Tesseract OCR")
    d.add_argument("--provider", choices=["google", "tesseract"], default="google")
    d.add_argument("--input", required=True, help="PDF, image, or image folder")
    d.add_argument("--out", required=True)
    d.add_argument("--api-key", default=None)
    d.add_argument("--dpi", type=int, default=300)
    d.add_argument("--workers", type=int, default=4)
    d.add_argument("--limit", type=int, default=None)
    d.add_argument("--lang", default=None, help="OCR language (default: bn / ben)")
    d.add_argument("--psm", type=int, default=3)
    d.add_argument("--tessdata", default=None)
    d.add_argument("--force", action="store_true")
    d.set_defaults(func=cmd_ocr)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--meta", help="JSON file with title/author/publisher/ISBN/series")
    common.add_argument("--title")
    common.add_argument("--author")
    common.add_argument("--publisher")
    common.add_argument("--isbn")
    common.add_argument("--series")
    common.add_argument("--series-index", type=int)
    common.add_argument("--subtitle")
    common.add_argument("--description")
    common.add_argument("--rights")
    common.add_argument("--language")
    common.add_argument("--colophon", help="text file, one colophon line per line")
    common.add_argument("--cover")
    common.add_argument("--images-dir")
    common.add_argument("--toc", help="chapter titles, one per line")
    common.add_argument("--front-title", default="সূচনা")
    common.add_argument("--mode", default="auto",
                        choices=["auto", "blank", "indent", "sentence", "lines"])
    common.add_argument("--digits", default="keep", choices=["keep", "bengali", "latin"])

    d = sub.add_parser("assemble", parents=[common], help="pages -> structured book.json")
    d.add_argument("--pages", required=True)
    d.add_argument("--out", required=True)
    d.set_defaults(func=cmd_assemble)

    d = sub.add_parser("proofread", help="dictionary proofreading + structural audit")
    d.add_argument("--book", required=True)
    d.add_argument("--dict", help=".dic/.aff, .txt, .csv or .json word list")
    d.add_argument("--freq", help="word<TAB>count table mined from a corpus")
    d.add_argument("--keep", help="proper nouns to leave alone, one per line")
    d.add_argument("--feedback",
                   help="TSV of human fixes: original<TAB>suggestion<TAB>applied<TAB>correct")
    d.add_argument("--min-confidence", type=float, default=0.9)
    d.add_argument("--no-apply", action="store_true")
    d.add_argument("--no-affixes", action="store_true")
    d.add_argument("--no-variants", action="store_true",
                   help="do not repair in-dictionary spellings that a frequency table marks as unused")
    d.add_argument("--out-dir")
    d.set_defaults(func=cmd_proofread)

    d = sub.add_parser("build", help="book.json -> EPUB 3")
    d.add_argument("--book", required=True)
    d.add_argument("-o", "--out", required=True)
    d.add_argument("--cover")
    d.add_argument("--images-dir")
    d.add_argument("--fonts")
    d.add_argument("--strict", action="store_true")
    d.set_defaults(func=cmd_build)

    d = sub.add_parser("run", parents=[common],
                       help="assemble + proofread + build in one go")
    d.add_argument("--pages", required=True)
    d.add_argument("--work", default="work")
    d.add_argument("-o", "--out", default="out/book.epub")
    d.add_argument("--dict")
    d.add_argument("--freq")
    d.add_argument("--keep")
    d.add_argument("--feedback")
    d.add_argument("--min-confidence", type=float, default=0.9)
    d.add_argument("--no-affixes", action="store_true")
    d.add_argument("--no-variants", action="store_true")
    d.add_argument("--fonts")
    d.set_defaults(func=cmd_run)

    d = sub.add_parser("fetch-corpus",
                       help="download public-domain Bengali EPUBs and mine word frequencies")
    d.add_argument("--out", default="corpus")
    d.add_argument("--limit", type=int, default=25)
    d.add_argument("--freq-out", default=os.path.join(HERE, "dict", "frequency.tsv"))
    d.add_argument("--no-mine", dest="mine", action="store_false")
    d.add_argument("--force", action="store_true")
    d.set_defaults(func=cmd_fetch_corpus, mine=True)

    d = sub.add_parser("fetch-dict", help="download a public Bengali word list")
    d.add_argument("--which", choices=sorted(DICT_FILES), default="439")
    d.add_argument("--out", default=os.path.join(HERE, "dict"))
    d.add_argument("--force", action="store_true")
    d.set_defaults(func=cmd_fetch_dict)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "ocr":
        args.lang = "bn" if args.provider == "google" else "ben"
    t0 = time.time()
    args.func(args)
    if args.command in ("ocr", "assemble", "proofread", "run", "build"):
        print(f"({time.time() - t0:.1f}s)")


if __name__ == "__main__":
    main()
