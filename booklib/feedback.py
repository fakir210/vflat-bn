"""Human wrong-correction reports, fed back into the proofreader.

The most useful report for vflat-bn is one row from proofreading.tsv with the
word it should have been:

  original  suggestion  applied  correct
  রাসটির     বাসটির      yes      রেসটির

``load`` reads such a TSV (the table shape used in CONTRIBUTING.md, header
optional), and ``overrides`` turns the rows into authoritative replacements
that the proofreader applies instead of guessing again.
"""
from __future__ import annotations

from . import unicode_bn as U

_HEADER = {
    "original": "original",
    "wrong": "original",
    "ocr": "original",
    "suggestion": "suggestion",
    "suggested": "suggestion",
    "applied": "applied",
    "correct": "correct",
    "should be": "correct",
    "should_be": "correct",
    "what it should be": "correct",
    "right": "correct",
}

_TRUTHY = {"yes", "y", "true", "1", "applied"}


def _is_header(cells):
    return sum(1 for c in cells if c.strip().lower() in _HEADER) >= 2


def _column_map(cells):
    cols = {}
    for i, cell in enumerate(cells):
        name = _HEADER.get(cell.strip().lower())
        if name and name not in cols:
            cols[name] = i
    return cols


def load(path):
    """Read a feedback TSV.

    Returns a list of ``{original, suggestion, applied, correct}`` dicts.
    Headerless files are read positionally: 2 columns are original/correct,
    3 are original/suggestion/correct, 4 add the applied flag.
    """
    rows = []
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        cols = None
        for line in f:
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cells = [c.strip() for c in line.split("\t")]
            if cols is None and _is_header(cells):
                cols = _column_map(cells)
                continue
            if cols is None:
                if len(cells) >= 4:
                    cols = {"original": 0, "suggestion": 1, "applied": 2, "correct": 3}
                elif len(cells) == 3:
                    cols = {"original": 0, "suggestion": 1, "correct": 2}
                elif len(cells) == 2:
                    cols = {"original": 0, "correct": 1}
                else:
                    continue

            def cell(name):
                i = cols.get(name)
                return cells[i] if i is not None and i < len(cells) else ""

            original = U.dictionary_key(cell("original"))
            correct = U.dictionary_key(cell("correct"))
            if not original or not correct or original == correct:
                continue
            rows.append({
                "original": original,
                "suggestion": U.dictionary_key(cell("suggestion")),
                "applied": cell("applied").lower() in _TRUTHY,
                "correct": correct,
            })
    return rows


def overrides(rows):
    """original -> correct. Later rows win, so a file can be edited in place."""
    out = {}
    for row in rows:
        if row.get("original") and row.get("correct"):
            out[row["original"]] = row["correct"]
    return out
