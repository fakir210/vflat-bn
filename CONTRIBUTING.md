# Contributing to vflat-bn

Thank you for helping make Bengali books readable. This project is deliberately
small and dependency-free, so almost every contribution can be tested in
minutes.

**You do not have to write code.** The most valuable contributions are real
scans, error reports, and modern word lists.

## Ways to help

### 1. Bring a real book (highest value)

Scan 5–10 pages of a Bengali book you own, export **TXT** or **DOCX** from
vFlat, and open an issue with the export attached (or a link). The synthetic
fixtures cannot capture real paper, real fonts, or real vFlat failures.

Please only share pages you have the right to share. Do **not** upload a whole
copyrighted book.

### 2. Report what the proofreader got wrong

Run the pipeline, then attach a few rows from `proofreading.tsv`:

| original | suggestion | applied | what it should be |
|---|---|---|---|
| `রাসটির` | `বাসটির` | yes | `রেসটির` (context: a race) |

That single row is enough to improve the confusion rules. Save it to a TSV and
pass it back with `--feedback` (see the README) to have the fix applied on the
next run, or attach it to an issue so the rules can be improved for everyone.

### 3. Improve the word data

- A **modern** Bengali frequency list (one `word<TAB>count` per line) is the
  single biggest precision win.
- Word lists must be redistributable. Say where the list came from and its
  license in the issue. Do not upload the GPL `BengaliWordList_439.txt` or
  copyrighted book text to this repository.
- Frequency tables mined from public-domain books can be published as counts,
  not as the books themselves.

### 4. Test on hardware

`adb pull` is only tested against the logic, not a real phone. Reports from
Android 10–15, different vFlat versions, and non-default export folders are
welcome.

### 5. Layout and EPUB

Better heading detection, running-head heuristics, scene-break handling,
footnote detection, and EPUB accessibility are all open.

## Development setup

Requirements: Python **3.9+**. The core has **no third-party dependencies**.

```bash
git clone https://github.com/<your-account>/vflat-bn.git
cd vflat-bn
python3 pipeline.py doctor
python3 -m unittest discover -s tests -v
```

Expected: all tests passing in under a second.

Optional tools:

```bash
brew install android-platform-tools    # adb, for phone pulls
brew install tesseract tesseract-lang  # offline OCR
pip install pymupdf                    # PDF input for Google Vision
```

## Project layout

| Path | Responsibility |
|---|---|
| `pipeline.py` | CLI and command wiring |
| `booklib/unicode_bn.py` | normalization, tokens, confusions, quotes |
| `booklib/dictionary.py` | dictionary loaders and affix expansion |
| `booklib/proofread.py` | candidates, confidence, reports, audit |
| `booklib/segment.py` | pages to chapters, headings, TOC |
| `booklib/epub.py` | EPUB 3 builder and validator |
| `booklib/corpus.py` | public-domain corpus download and counts |
| `booklib/providers/` | vFlat, Google Vision, Tesseract |
| `tests/` | unittest suite and Bengali fixtures |

## Making a change

1. Fork the repository and create a branch: `git checkout -b fix/some-bug`.
2. Add a test that fails before your change. Fixtures belong in
   `tests/fixtures/`.
3. Keep the standard library only. If an optional tool is needed, import it
   lazily and degrade with a clear message (see `pymupdf` and `adb`).
4. Run `python3 -m unittest discover -s tests -v`.
5. Open a pull request describing **what was wrong** and **how the test proves
   it is fixed**.

### Rules for text data in commits

- No copyrighted book text.
- No GPL dictionary data in the repository. It is downloaded by `fetch-dict`
  into `dict/`, which is ignored by git.
- No downloaded EPUBs. `corpus/` is ignored.
- Small, synthetic Bengali fixtures are welcome.

### Code style

- Python 3.9 compatible: no `match`, no `str.removeprefix`.
- Prefer clear names and short functions over clever code.
- Comments should explain *why*, not restate the line.
- Keep output human-readable: one line per page, no progress spam.

## Good first issues

Look for the `good first issue` label. Typical starter tasks:

- add a dictionary format (e.g. StarDict) to `dictionary.py`;
- add a structural audit rule (orphan punctuation, repeated paragraph);
- improve one confusion pair with before/after examples;
- add a fixture for a vFlat export shape that currently fails;
- document a platform-specific setup step.

## Reporting bugs

Include:

- the exact command;
- Python version and OS;
- `python3 pipeline.py doctor` output (remove API keys);
- the smallest input that reproduces it;
- the full traceback, if any.

Open an issue with the **Bug report** template. For security issues, do not open
a public issue; use GitHub's private vulnerability reporting on the repository.

## Code of conduct

Be respectful, assume good faith, and critique the code rather than the person.
Harassment or discrimination is not welcome. Maintainers may remove comments or
contributions that violate this, and will explain why.

## License

By contributing, you agree that your code is released under the MIT License in
`LICENSE`. Bundled Noto fonts remain under the SIL Open Font License; see
`assets/fonts/OFL.txt`. Downloaded dictionaries and corpora keep their own
licenses and are not part of the source distribution.
