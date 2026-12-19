"""Dictionary-driven proofreading for Bengali OCR output.

Strategy, in order of preference:
  1. known word                      -> untouched
  2. one-character OCR confusion     -> candidate (শ/ষ/স, ন/ণ, ে/ৈ ...)
  3. dropped or extra character      -> candidate via delete / common insert
  4. adjacent transposition          -> candidate
  5. wrongly split or joined words   -> "দুই শব্দ" / "একশব্দ"

Candidates are ranked by edit kind, dictionary frequency (when the dictionary
has it) and how often the candidate already appears elsewhere in the book.
Only high-confidence repairs are applied; everything is written to a review
TSV so a human can inspect the rest.
"""
from __future__ import annotations

import json
import math
import os
import re
from collections import Counter

from . import unicode_bn as U
from . import numbers
from .dictionary import Lexicon, corpus_lexicon

_CONF = U.confusion_map()
_INSERT = U.COMMON_INSERT

_BASE = {
    "transpose": 0.74,
    "confusion": 0.71,
    "nukta": 0.70,
    "delete": 0.66,
    "insert": 0.60,
    "split": 0.58,
    "join": 0.64,
}


def _variants(word: str):
    """Yield (candidate, kind) one edit away, biased to Bengali OCR errors."""
    seen = set([word])
    n = len(word)
    # substitutions limited to documented confusions
    for i, ch in enumerate(word):
        for rep in _CONF.get(ch, ()):  # type: ignore[arg-type]
            cand = word[:i] + rep + word[i + 1:]
            if cand not in seen:
                seen.add(cand)
                yield cand, "confusion"
    # nukta / hasanta toggles
    for i, ch in enumerate(word):
        if ch == "\u09bc" and i > 0:
            cand = word[:i] + word[i + 1:]
        elif U.is_bengali(ch) and ch not in U._MATRA_RANGE and i + 1 < n and word[i + 1] != "\u09bc":
            cand = word[:i + 1] + "\u09bc" + word[i + 1:]
        else:
            continue
        if cand not in seen:
            seen.add(cand)
            yield cand, "nukta"
    # deletions
    for i in range(n):
        cand = word[:i] + word[i + 1:]
        if len(cand) >= 2 and cand not in seen:
            seen.add(cand)
            yield cand, "delete"
    # insertions of characters OCR commonly hallucinates
    for i in range(n + 1):
        for rep in _INSERT:
            cand = word[:i] + rep + word[i:]
            if cand not in seen:
                seen.add(cand)
                yield cand, "insert"
    # adjacent transposition
    for i in range(n - 1):
        if word[i] == word[i + 1]:
            continue
        cand = word[:i] + word[i + 1] + word[i] + word[i + 2:]
        if cand not in seen:
            seen.add(cand)
            yield cand, "transpose"


_NUKTA_ADD = {"\u09af": "\u09df", "\u09a1": "\u09dc", "\u09a2": "\u09dd"}
_NUKTA_REMOVE = {v: k for k, v in _NUKTA_ADD.items()}


def _nukta_variants(word: str):
    """Only the unambiguous OCR failure: য/ড/ঢ written without its nukta.

    Other one-edit pairs (স/শ, ন/ণ, an extra letter) are frequently two real
    words, so they are never rewritten for words already in the dictionary.
    """
    for i, ch in enumerate(word):
        if ch in _NUKTA_ADD:
            yield word[:i] + _NUKTA_ADD[ch] + word[i + 1:], "nukta"
        elif ch in _NUKTA_REMOVE:
            yield word[:i] + _NUKTA_REMOVE[ch] + word[i + 1:], "nukta"


class Corrector:
    def __init__(self, lexicon: Lexicon, corpus: Lexicon = None,
                 keep=(), min_confidence: float = 0.90, max_candidates: int = 400,
                 variants: bool = True, overrides=None):
        self.lex = lexicon
        self.corpus = corpus or Lexicon({}, "none")
        self.keep = set(k.strip() for k in keep if k and k.strip())
        self.min_confidence = min_confidence
        self.max_candidates = max_candidates
        # In-dictionary OCR variants (e.g. হযেছে) can only be spotted when a
        # frequency table says the spelling is essentially unused.
        self.variants = variants
        # Human-confirmed fixes from a feedback TSV. They are authoritative and
        # applied even to words the dictionary already accepts.
        self.overrides = {U.dictionary_key(k): v for k, v in (overrides or {}).items()
                          if k and v}

    # -- scoring ---------------------------------------------------------
    def _freq_boost(self, word: str) -> float:
        f = self.lex.freq(word)
        boost = 0.0
        if f > 0:
            boost = 0.12 * min(1.0, math.log10(1 + f) / 3.0)
        else:
            c = self.corpus.freq(word)
            if c >= 3:
                boost = 0.05
            elif c == 2:
                boost = 0.02
        return boost

    def _confidence(self, kind: str, candidate: str, unique: bool) -> float:
        conf = _BASE.get(kind, 0.55) + self._freq_boost(candidate)
        if unique:
            conf += 0.08
        if (self.lex.freq(candidate) < 3
                and kind in ("confusion", "transpose", "nukta")):
            # A single plausible Bengali spelling is a strong signal on its
            # own; a handful of corpus hits should not weaken that.
            conf = max(conf, 0.91 if unique else 0.84)
        return round(min(0.98, conf), 3)

    # -- candidates ------------------------------------------------------
    def suggest_variant(self, word: str):
        """Return a repair for a word that IS in the lexicon but is dominated
        by a one-edit variant, e.g. হযেছে vs হয়েছে.

        Only runs when the lexicon carries frequencies; the original must be
        unused while the candidate is genuinely common.
        """
        key = U.dictionary_key(word)
        if (not self.variants
                or not (self.lex.has_frequency or self.corpus.has_frequency)
                or len(key) < 3 or key in self.keep
                or not U.has_bengali_letter(key)):
            return None
        base = (self.lex.freq(key) if self.lex.has_frequency
                else self.corpus.freq(key))
        found = []
        for cand, kind in _nukta_variants(key):
            if cand == key or cand not in self.lex:
                continue
            f = max(self.lex.freq(cand), self.corpus.freq(cand))
            if f < 10:
                continue
            if base and f < base * 20:
                continue
            conf = 0.90 + min(0.05, math.log10(1 + f) / 60.0)
            if kind in ("confusion", "nukta"):
                conf += 0.02
            found.append((round(min(0.97, conf), 3), cand, kind))
        if not found:
            return None
        found.sort(key=lambda r: (-r[0], -max(self.lex.freq(r[1]), self.corpus.freq(r[1])), r[1]))
        conf, suggestion, reason = found[0]
        return {
            "suggestion": suggestion,
            "confidence": conf,
            "reason": f"variant-{reason}",
            "action": "sub",
            "alternatives": [r[1] for r in found[1:4]],
        }

    def suggest(self, word: str):
        """Return best {suggestion, confidence, reason, alternatives} or None."""
        key = U.dictionary_key(word)
        override = self.overrides.get(key)
        if override:
            return {"suggestion": override, "confidence": 0.99,
                    "reason": "feedback", "action": "sub", "alternatives": []}
        if len(key) < 2 or key in self.keep or key in self.lex:
            return None
        if not U.has_bengali_letter(key):
            return None

        found = {}
        for cand, kind in _variants(key):
            if cand in self.lex and cand != key:
                found.setdefault(cand, kind)

        splits = []
        for i in range(2, len(key) - 1):
            a, b = key[:i], key[i:]
            if len(a) >= 2 and len(b) >= 2 and a in self.lex and b in self.lex:
                splits.append((a, b))

        if not found and not splits:
            return None

        ranked = []
        for cand, kind in found.items():
            ranked.append((self._confidence(kind, cand, len(found) == 1), cand, kind, "sub"))
        for a, b in splits:
            both = self.lex.freq(a) > 0 and self.lex.freq(b) > 0
            conf = _BASE["split"] + (0.16 if both else 0.04)
            conf += self._freq_boost(a) + self._freq_boost(b)
            ranked.append((min(0.95, round(conf, 3)), f"{a} {b}", "split", "split"))

        ranked.sort(key=lambda r: (-r[0], r[1]))
        if not ranked:
            return None
        conf, suggestion, reason, action = ranked[0]
        return {
            "suggestion": suggestion,
            "confidence": conf,
            "reason": reason,
            "action": action,
            "alternatives": [r[1] for r in ranked[1:4]],
        }


def _apply_edits(text: str, edits):
    """Apply (start, end, replacement) edits, rightmost first."""
    for start, end, repl in sorted(edits, key=lambda e: e[0], reverse=True):
        text = text[:start] + repl + text[end:]
    return text


def correct_paragraph(text: str, corrector: Corrector, apply_threshold=None):
    """Return (new_text, corrections) for one paragraph.

    Edits are only written into new_text when apply_threshold is set and the
    candidate clears it; every candidate is still reported.
    """
    tokens = list(U.word_tokens(text))
    edits, corrections = [], []
    skip_next = False

    for idx, (tok, start, end) in enumerate(tokens):
        if skip_next:
            skip_next = False
            continue
        key = U.dictionary_key(tok)
        if not key or key in corrector.keep:
            continue

        in_lexicon = key in corrector.lex
        if key in corrector.overrides:
            result = corrector.suggest(tok)
        else:
            result = corrector.suggest_variant(tok) if in_lexicon else corrector.suggest(tok)
        if result is None and not in_lexicon:
            # try joining with the following token: "এক শব্দ" -> "একশব্দ"
            if idx + 1 < len(tokens):
                nxt, nstart, nend = tokens[idx + 1]
                between = text[end:nstart]
                nkey = U.dictionary_key(nxt)
                joined = key + nkey
                if between.isspace() and len(joined) >= 4 and joined in corrector.lex:
                    conf = corrector._confidence("join", joined, True)
                    result = {"suggestion": joined, "confidence": conf,
                              "reason": "join", "action": "join", "alternatives": []}
                    end = nend
                    skip_next = True
        if result is None:
            continue

        repl = result["suggestion"]
        apply = (apply_threshold is not None
                 and result["confidence"] >= apply_threshold
                 and result["action"] != "split")
        if apply:
            edits.append((start, end, repl))
        corrections.append({
            "original": tok,
            "suggestion": repl,
            "confidence": result["confidence"],
            "reason": result["reason"],
            "alternatives": result["alternatives"],
            "start": start,
            "end": end,
            "applied": apply,
            "context": text[max(0, start - 35):min(len(text), end + 35)],
        })
    return _apply_edits(text, edits), corrections


def _iter_paragraphs(book):
    for ci, chapter in enumerate(book.get("chapters", [])):
        for pi, para in enumerate(chapter.get("paragraphs", [])):
            yield ci, pi, chapter, para


def run(book, lexicon: Lexicon, min_confidence: float = 0.90,
        keep=(), apply: bool = True, dry_run: bool = False, variants: bool = True,
        overrides=None):
    """Proofread a book dict in place (unless dry_run). Returns a report dict."""
    full_text = "\n".join(p for _, _, _, p in _iter_paragraphs(book))
    corpus = corpus_lexicon(full_text)
    corrector = Corrector(lexicon, corpus, keep=keep, min_confidence=min_confidence,
                          variants=variants, overrides=overrides)

    all_corrections = []
    applied = 0
    changed_paras = 0
    threshold = min_confidence if (apply and not dry_run) else None
    for ci, pi, chapter, para in _iter_paragraphs(book):
        new_text, corrections = correct_paragraph(para, corrector, threshold)
        for c in corrections:
            c["chapter_index"] = ci
            c["chapter"] = chapter.get("title", "")
            c["paragraph_index"] = pi
            all_corrections.append(c)
        if threshold is not None and new_text != para:
            chapter["paragraphs"][pi] = new_text
            changed_paras += 1
            applied += sum(1 for c in corrections if c["applied"])

    by_kind = Counter(c["reason"] for c in all_corrections)
    report = {
        "dictionary": lexicon.summary(),
        "tokens_flagged": len(all_corrections),
        "applied": applied,
        "paragraphs_changed": changed_paras,
        "by_kind": dict(by_kind),
        "corrections": all_corrections,
    }
    return report


def write_review(report, path: str):
    rows = ["applied\tconfidence\treason\toriginal\tsuggestion\tchapter\tparagraph\tcontext"]
    for c in report["corrections"]:
        ctx = c["context"].replace("\t", " ")
        rows.append("\t".join([
            "yes" if c["applied"] else "no",
            f'{c["confidence"]:.3f}',
            c["reason"],
            c["original"],
            c["suggestion"],
            str(c.get("chapter", "")),
            str(c.get("paragraph_index", "")),
            ctx,
        ]))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")


def write_corrections(report, path: str, only_applied: bool = True):
    mapping = {}
    for c in report["corrections"]:
        if only_applied and not c["applied"]:
            continue
        if " " in c["suggestion"]:
            continue
        mapping.setdefault(c["original"], c["suggestion"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=1, sort_keys=True)
    return mapping


def write_summary(report, path: str):
    lines = ["# Proofreading report", "",
             f"- Dictionary: {report['dictionary']}",
             f"- Flagged tokens: {report['tokens_flagged']}",
             f"- Applied automatically: {report['applied']}",
             f"- Paragraphs changed: {report['paragraphs_changed']}", ""]
    if report["by_kind"]:
        lines.append("| repair kind | count |")
        lines.append("| --- | --- |")
        for kind, count in sorted(report["by_kind"].items(), key=lambda kv: -kv[1]):
            lines.append(f"| {kind} | {count} |")
    top = [c for c in report["corrections"] if not c["applied"]][:40]
    if top:
        lines += ["", "## Needs review (top 40)", "",
                  "| original | suggestion | conf | reason | context |",
                  "| --- | --- | --- | --- | --- |"]
        for c in top:
            ctx = c["context"].replace("|", "\\|")
            lines.append(f"| {c['original']} | {c['suggestion']} | {c['confidence']:.2f} "
                         f"| {c['reason']} | {ctx} |")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# --------------------------------------------------------------------------
# Structural checks that do not need a dictionary
# --------------------------------------------------------------------------

_ORPHAN_MATRA = re.compile(r"(?:^|\s)[\u09be-\u09cd\u09d7]")


def audit(book):
    """Return a list of paragraph-level issues a human should look at."""
    issues = []
    for ci, pi, chapter, para in _iter_paragraphs(book):
        problems = []
        if "|" in para:
            problems.append("stray '|'")
        if _ORPHAN_MATRA.search(para):
            problems.append("matra at word start")
        if re.search(r"[A-Za-z]", para) and U.has_bengali(para):
            problems.append("Latin letters mixed in")
        if re.search(r"\b([\u0980-\u09ff]{2,})\s+\1\b", para):
            problems.append("duplicated word")
        if any(True for _ in numbers.mixed_digit_scripts(para)):
            problems.append("mixed digit scripts")
        if para.count("“") != para.count("”") or para.count("‘") != para.count("’"):
            problems.append("unbalanced quotes")
        if len(para) > 60 and not U.ends_sentence(para):
            problems.append("no sentence terminator")
        if problems:
            issues.append({"chapter": chapter.get("title", ""), "chapter_index": ci,
                           "paragraph_index": pi, "problems": problems,
                           "text": para[:160]})
    return issues
