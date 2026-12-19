# vflat-bn

[![tests](https://github.com/fakir210/vflat-bn/actions/workflows/tests.yml/badge.svg)](https://github.com/fakir210/vflat-bn/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Scan a Bengali book with **vFlat on Android**, proofread the OCR text against a
Bengali dictionary, and build a reflowable, structured **EPUB 3** — over USB,
from the command line.

```
vFlat (phone) ──USB/ADB──> TXT/DOCX/ZIP ─┐
                                        ├─> pages/*.json ─> book.json
Google Vision / Tesseract ──────────────┘        │
                                                 ├─> proofreading (dictionary + frequency)
                                                 └─> out/book.epub
```

No third-party Python packages are required for the core pipeline (Python 3.9+,
standard library only). Optional: `pymupdf` for PDF input, `tesseract` for
offline OCR.

> **Contributions wanted.** Real vFlat exports, examples of wrong corrections,
> and a modern Bengali frequency list are more useful than code right now. See
> [`CONTRIBUTING.md`](CONTRIBUTING.md) for the short list of what matters.

---

## Quick start

```bash
cd vflat-bn

# 0. see what is available on this machine
python3 pipeline.py doctor

# 1. pull vFlat exports from the phone (USB debugging on)
python3 pipeline.py pull --dest raw/vflat

# 2. import TXT/DOCX/ZIP exports into page JSON
python3 pipeline.py vflat --input raw/vflat --out work/pages

# 3. chapter structure (optional TOC file, one title per line)
python3 pipeline.py assemble --pages work/pages --toc toc.txt \
    --title "বইয়ের নাম" --author "লেখক" --out work/book.json

# 4. dictionary + frequency data (once)
python3 pipeline.py fetch-dict
python3 pipeline.py fetch-corpus --out corpus --limit 25

# 5. proofread and build
#    (fetch-corpus writes dict/frequency.tsv by default)
python3 pipeline.py proofread --book work/book.json \
    --dict dict/BengaliWordList_439.txt --freq dict/frequency.tsv
python3 pipeline.py build --book work/book.proofed.json -o out/book.epub
```

`run` does steps 3–5 in one command:

```bash
python3 pipeline.py run --pages work/pages --toc toc.txt \
    --title "বইয়ের নাম" --author "লেখক" \
    --dict dict/BengaliWordList_439.txt --freq dict/frequency.tsv \
    --work work -o out/book.epub
```

---

## 1. Scanning with vFlat and getting files off the phone

vFlat has **no API or CLI**, so the scan/recognise steps are manual taps in the
app. The cable is used only to copy the finished exports.

1. Scan the pages in vFlat, run **Recognise Text**, then
   **Export / Share → TXT** (or DOCX, or ZIP).
2. Save to `Download` on the phone.
3. On the Mac:

   ```bash
   brew install android-platform-tools      # provides adb
   python3 pipeline.py pull --dest raw/vflat
   ```

   On the phone: **Settings → About → tap Build number 7× → Developer options
   → USB debugging**, then accept the RSA prompt.

`pull` scans the usual vFlat/Download folders and also one level of
subdirectories. If your export went somewhere else, pass the folder shown in
vFlat's share screen:

```bash
python3 pipeline.py pull --dest raw/vflat --path /sdcard/MyFolder
```

### What vFlat's text export is (and is not)

- TXT is **plain text**: no paragraphs, headings, or geometry. Blank lines,
  indentation, or sentence ends are the only structural signals.
- DOCX keeps one paragraph per line and page breaks; the importer uses that.
- ZIP exports are unpacked and each `*.txt` becomes a page.

vFlat's free OCR allowance is small (roughly a dozen pages per month); a
226-page book needs the paid tier. Check the current in-app pricing.

For layout-aware OCR (paragraph boxes, confidence, running-head detection),
use **Google Vision** instead — or in addition.

---

## 2. OCR options

### A. Google Cloud Vision (batch, layout-aware, scriptable)

This is the same OCR family as Google Lens, but callable: one request per page,
paragraph geometry and confidence returned, no tapping.

One-time setup:

1. Create/select a Google Cloud project.
2. **APIs & Services → Library → Cloud Vision API → Enable**.
3. **APIs & Services → Credentials → Create credentials → API key**.
4. Make sure billing is active. The free tier is about **1,000 document pages
   per month**; check current pricing.
5. `export GOOGLE_VISION_API_KEY="..."` (or pass `--api-key`).

```bash
python3 pipeline.py ocr --provider google --input book.pdf --out work/pages
# or a folder of JPG/PNG pages, or a single image
python3 pipeline.py ocr --provider google --input scans/ --out work/pages
```

- PDF input is rendered at 300 dpi and needs `pip install pymupdf`. Otherwise
  scan to JPG in vFlat and pass the folder.
- Use `--workers 4`, `--limit 5` for a cheap trial, `--force` to redo.
- Annotation: `GOOGLE_ACCESS_TOKEN` is also accepted for OAuth instead of a key.
- A `403` almost always means the API is not enabled, billing is off, or the key
  is restricted to another app/site.

### B. Tesseract (offline, free)

```bash
brew install tesseract tesseract-lang     # includes ben
python3 pipeline.py ocr --provider tesseract --input scans/ --out work/pages \
    --lang ben --psm 3
```

Quality on Bengali book pages is well below Vision. Keep it for drafts, tests,
or when no network/API budget is available.

---

## 3. Structure: pages → chapters

```bash
python3 pipeline.py assemble --pages work/pages --out work/book.json \
    --toc toc.txt --mode auto --digits keep
```

`--toc` is optional but strongly recommended: one chapter title per line. Titles
are matched fuzzily (NFC, punctuation and digits ignored) against the text.

What the assembler does:

- drops repeated first/last lines (running heads/footers) and page-number lines;
- drops geometry-based header/footer blocks when a layout provider was used;
- rebuilds paragraphs from blank lines (`blank`), indentation (`indent`),
  sentence-end + short-line heuristics (`sentence`), or raw lines (`lines`);
- detects headings when there is no TOC: short, unpunctuated, title-like lines;
- merges page fragments so a paragraph split across pages is joined;
- records `page_start`/`page_end` per chapter and warnings for missing TOC titles.

`--digits bengali|latin|keep` converts digit scripts; `keep` is the default so
the printed book is not altered.

Output `book.json`:

```json
{
  "metadata": {"title": "...", "author": "...", "publisher": "...", "...": "..."},
  "chapters": [
    {"title": "প্রথম অধ্যায়", "paragraphs": ["..."], "images": [],
     "page_start": 1, "page_end": 12}
  ],
  "source": {"pages": 226, "provider": "vflat"},
  "warnings": []
}
```

Page JSON (one file per page) has the shape
`{page, provider, width, height, blocks:[{type,text,bbox,confidence}], meta}`.
`bbox` is `[left, top, right, bottom]` in pixels when the provider supplies it.

---

## 4. Dictionary proofreading

### Supported dictionary formats (auto-detected)

| Format | Notes |
| --- | --- |
| `.dic` + sibling `.aff` | Hunspell; affixes expanded into real forms |
| `.txt` | one word per line; optional `word<TAB>count` |
| `.csv` / `.tsv` | `word,freq` or `word\tfreq`; header optional |
| `.json` | `{"word": freq}`, `[{"word":..., "freq":...}]`, or `["word"]` |
| `.gz` | any of the above, gzipped |

### Where to get Bengali words

```bash
python3 pipeline.py fetch-dict      # MinhasKamal/BengaliDictionary, ~439k words
```

License: **GPL-3.0**, data by Minhas Kamal. Use it locally; do not redistribute
the data without complying with the GPL.

Caveat, measured on real OCR text: this list is **permissive**. It contains
common OCR-style variants such as `হযেছে` and `শব্দভান্ডার`, so validity alone
cannot flag them. It still catches ~90% of tokens and most one-edit errors.

A stricter alternative is LibreOffice's Bengali Hunspell dictionary
(`LibreOffice/dictionaries`, `bn_BD`, GPL-2.0):

```bash
git clone --depth 1 https://github.com/LibreOffice/dictionaries /tmp/lo-dict
python3 pipeline.py proofread --book work/book.json \
    --dict /tmp/lo-dict/bn_BD/bn_BD.dic
```

It has high precision but misses about a third of real inflected forms
(`বলল`, `দিকে`, `হয়েছে`), so it is not a good sole dictionary for prose.

Your own list (the promised ~1M words) is the best option: drop it in `dict/`
and pass it with `--dict`. If it has frequencies, even better.

### Frequency data from public-domain books

`fetch-corpus` downloads out-of-copyright Bengali EPUBs from
[`eedeidk/bongboi`](https://github.com/eedeidk/bongboi) and counts word
occurrences:

```bash
python3 pipeline.py fetch-corpus --out corpus --limit 25
# -> corpus/*.epub and dict/frequency.tsv
```

Frequencies are not used to decide *whether* a word is valid; they rank repair
candidates and enable one extra check:

> If a spelling is in the dictionary but has **zero** occurrences in the corpus,
> while a missing-nukta variant (`হযেছে` → `হয়েছে`) has real occurrences, the
> variant is applied at high confidence.

This is deliberately limited to nukta (`য/য়`, `ড/ড়`, `ঢ/ঢ়`) because other
one-edit pairs (স/শ, ন/ণ, one extra letter) are frequently *two real words*.
In particular, `এটি` is never rewritten to `একটি`.

Caveat: bongboi is mostly 1871–1956 material with older orthography. It is good
evidence for function words and common vocabulary, not a modern frequency
dictionary. Supply a modern frequency table with `--freq` if you have one.

### What gets repaired

1. known word → untouched (except the frequency-backed nukta check above);
2. one-character OCR confusion (`শ/ষ/স`, `ন/ণ`, `ি/ী`, `ু/ূ`, …);
3. dropped or hallucinated character;
4. adjacent transposition;
5. wrongly split or joined words — **reported, never auto-applied**.

Only repairs at or above `--min-confidence` (default **0.90**) are written into
the book. Splits always require a human. Pure digit tokens, Latin text, URLs and
identifiers are never touched.

Outputs (in `--out-dir`, default the book's folder):

| File | Contents |
| --- | --- |
| `book.proofed.json` | the corrected book, ready for `build` |
| `proofreading.tsv` | every candidate, applied or not, with context |
| `proofreading.md` | human summary + top 40 items needing review |
| `corrections.json` | applied `original → replacement` map |
| `audit.tsv` | structural issues that need no dictionary |

Structural audit flags: stray `|`, matras at word start, Latin letters mixed
into Bengali, duplicated words, mixed digit scripts, unbalanced quotes, and very
long paragraphs with no sentence terminator.

Useful flags: `--keep proper_nouns.txt` (one per line), `--no-apply` (report
only), `--no-variants`, `--no-affixes`, `--min-confidence 0.95`.

### Feeding back wrong corrections

When a row in `proofreading.tsv` is wrong, save the corrected row to a TSV and
pass it with `--feedback`. Columns are `original`, `suggestion`, `applied`,
`correct` (header optional; 2 to 4 columns read positionally):

```
রাসটির	বাসটির	yes	রেসটির
```

Each `original -> correct` pair becomes authoritative: it is applied at high
confidence even when the dictionary already accepts the original word, and it
is listed in `proofreading.tsv` with reason `feedback`. Works on `proofread`
and `run`.

Honest expectation: on 40 pages of noisy Tesseract output, 14 repairs were
applied; about 12 were right, 1 debatable, 1 wrong (`রাসটির` → `বাসটির`).
Always skim `proofreading.tsv` before publishing — that is what it is for.

---

## 5. EPUB build

```bash
python3 pipeline.py build --book work/book.proofed.json -o out/book.epub \
    --cover cover.jpg --images-dir illustrations/
```

- EPUB 3 with NCX + nav document, per-chapter XHTML, cover, colophon.
- Embeds Noto Serif Bengali (bundled in `assets/fonts/`, SIL OFL 1.1); falls
  back to `../vol34/epub/fonts` when present, or pass `--fonts DIR`.
- `chapter["images"]` lists filenames resolved inside `--images-dir`.
- `metadata` supports title, subtitle, author, publisher, isbn, series,
  series_index, description, rights, language, subjects, date, colophon,
  cover, images_dir, ocr_note.
- The builder validates structure after writing (`mimetype` first and stored,
  container, OPF, nav, spine). `--strict` makes validation failure exit non-zero.

The output is reflowable and structure-aware, not a page facsimile: headings,
story titles, scene breaks and illustrations survive; exact page placement does
not.

---

## 6. Commands

| Command | Purpose |
| --- | --- |
| `doctor` | check adb, PyMuPDF, Tesseract, fonts, API key, dictionaries |
| `pull` | copy vFlat TXT/DOCX/ZIP exports from Android over USB |
| `vflat` | import exports into page JSON |
| `ocr` | Google Vision or Tesseract OCR (PDF/image/folder) |
| `assemble` | pages → structured `book.json` |
| `proofread` | dictionary repair + structural audit |
| `build` | `book.json` → EPUB 3 |
| `run` | assemble + proofread + build |
| `fetch-dict` | download the ~439k Bengali word list |
| `fetch-corpus` | download public-domain EPUBs and mine frequencies |

`python3 pipeline.py <command> --help` lists every flag.

---

## 7. Tests

```bash
python3 -m unittest discover -s tests -v
```

56 tests cover Unicode normalization (including nukta composition), dictionary
loaders (plain/CSV/JSON/Hunspell affixes), OCR response parsing, page layout and
heading detection, proofreading rules, number words, EPUB structure, and a full
CLI end-to-end run. Fixtures live in `tests/fixtures/`.

---

## 8. Limitations

- **vFlat cannot be automated.** OCR and export are manual in-app steps. Only
  the file transfer and everything after it are scriptable.
- **vFlat TXT loses layout.** Headings and paragraphs are inferred, not known.
  Google Vision is the layout-aware path.
- **Vision costs money** beyond the free monthly pages; a 226-page book is one
  pass, but re-runs add up. Use `--force` sparingly.
- **The 439k list accepts some OCR noise**; a curated/frequency-ranked list from
  you will improve precision.
- **bongboi is old orthography.** Useful, but not a modern frequency dictionary.
- **Automatic repairs are conservative.** Splits are never applied; borderline
  substitutions are reported for review.
- **No PDF output and no page images in the EPUB** unless you supply
  illustrations; the goal is a clean reflowable text edition.
- `pymupdf` is not available in the system Python 3.9 here; use a venv (the
  existing `vol34/venv` has it) or scan to images.

---

## 9. Links that were reviewed

| Link | Verdict |
| --- | --- |
| [`eedeidk/bongboi`](https://github.com/eedeidk/bongboi) | **Used** as an optional frequency corpus. 217 public-domain Bengali EPUBs; `fetch-corpus` downloads and counts them locally. Nothing is redistributed. |
| [`AhmedNazir/eBanglaLibrary`](https://github.com/AhmedNazir/eBanglaLibrary) + its Colab | **Not used.** Scrapes chapters from a book website with BeautifulSoup and packs them with ebooklib; unrelated to OCR/layout and raises copyright/ToS issues. Our EPUB builder already covers the output stage. |
| [`lorenzodifuccia/safaribooks`](https://github.com/lorenzodifuccia/safaribooks) | **Not used.** Downloads paywalled O'Reilly/Safari books using account cookies; unrelated to this pipeline and not appropriate to integrate. |

---

## 10. Layout

```
vflat-bn/
  pipeline.py              CLI: doctor, pull, vflat, ocr, assemble,
                           proofread, build, run, fetch-dict, fetch-corpus
  booklib/
    unicode_bn.py          NFC, nukta composition, tokens, confusions, quotes
    dictionary.py          Hunspell/TXT/CSV/JSON/gzip loaders, affix expansion
    proofread.py           candidates, confidence, variants, audit, reports
    segment.py             running heads, paragraphs, headings, TOC, chapters
    epub.py                EPUB 3 builder + structural validator
    adb.py                 USB pull from Android
    numbers.py             Bengali/Latin digits, lakh/crore number words
    corpus.py              bongboi download + frequency mining
    providers/
      base.py              page JSON I/O, PDF rendering, image listing
      google_vision.py     DOCUMENT_TEXT_DETECTION batch OCR
      vflat.py             TXT/DOCX/ZIP import
      tesseract.py         offline TSV OCR
  tests/                   unittest suite + Bengali fixtures
  dict/                    fetched word list and frequency.tsv
  corpus/                  downloaded public-domain EPUBs (git-ignore this)
```

Fonts are bundled under `assets/fonts/` (Noto Serif Bengali, SIL OFL 1.1);
`../vol34/epub/fonts` is used as a fallback when present. Do not modify
`vol34/`; it is a separate, existing project.

---

## 11. Contributing

Issues and pull requests are welcome. Start with
[`CONTRIBUTING.md`](CONTRIBUTING.md); it explains:

- how to run the tests (no dependencies, under a second);
- the data rules (no copyrighted books, no GPL dictionary in git);
- the highest-value help: real vFlat exports, wrong-correction examples, and a
  modern frequency list;
- good first issues such as a new dictionary format or one better confusion
  pair.

If you are unsure where to start, open an issue with a sample of your book's
export and say what looks wrong. That is enough.

## 12. License

- **Code:** MIT — see [`LICENSE`](LICENSE).
- **Bundled fonts:** Noto Serif Bengali, SIL Open Font License 1.1 — see
  [`assets/fonts/OFL.txt`](assets/fonts/OFL.txt).
- **Downloaded data:** `fetch-dict` retrieves GPL-3.0 word data; `fetch-corpus`
  retrieves public-domain EPUBs. Neither is part of this repository, and each
  keeps its own license. Check before redistributing.
