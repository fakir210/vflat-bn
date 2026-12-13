"""Turn OCR pages (with or without geometry) into structured chapters.

Handles the two very different inputs:
  * layout-aware providers (Google Vision, Tesseract) -> blocks with bboxes,
    so running heads, footers and page numbers can be identified by position;
  * plain-text providers (vFlat TXT/DOCX) -> lines, so headers/footers are
    found by repetition and paragraphs are rebuilt from blank lines,
    indentation, or sentence-end + short-line heuristics.
"""
from __future__ import annotations

import os
import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from . import unicode_bn as U

_HEADER_ZONE = 0.07
_FOOTER_ZONE = 0.93
_MAX_HEAD_LEN = 90


def _title_key(text: str) -> str:
    text = U.normalize_line(text).lower()
    text = re.sub(r"[\s।॥.,;:!?\"'“”‘’()\[\]{}—–\-…*•·/\\|]+", "", text)
    return text


def _signature(text: str) -> str:
    return U.digit_signature(_title_key(text))


def _is_heading_text(text: str) -> bool:
    text = U.normalize_line(text)
    if not text or len(text) > 60:
        return False
    if U.page_number_like(text):
        return False
    if any(q in text for q in "\"“”‘’"):
        return False
    if U.ends_sentence(text):
        return False
    if re.match(r"^[\s,;:।.\-–—]", text):
        return False
    # headings are usually a handful of words with no sentence punctuation
    if "," in text:
        return False
    return True


def _drop_running_lines(pages_lines):
    """Remove repeated first/last lines that are running heads or footers."""
    counts = Counter()
    for lines in pages_lines:
        seen = set()
        for line in lines[:2] + lines[-2:]:
            sig = _signature(line)
            if sig and len(sig) <= _MAX_HEAD_LEN and sig not in seen:
                counts[sig] += 1
                seen.add(sig)
    threshold = max(2, int(len(pages_lines) * 0.2))
    repeated = {sig for sig, n in counts.items() if n >= threshold}
    cleaned = []
    for lines in pages_lines:
        keep = []
        for i, line in enumerate(lines):
            sig = _signature(line)
            in_zone = i < 2 or i >= len(lines) - 2
            if in_zone and (sig in repeated or U.page_number_like(line)):
                continue
            keep.append(line)
        cleaned.append(keep)
    return cleaned, repeated


def _rebuild_paragraphs(lines, mode):
    """Join OCR line-wraps back into paragraphs."""
    if not lines:
        return []
    text = "\n".join(lines)
    if mode == "lines":
        return [U.clean_paragraph(l) for l in lines if l.strip()]
    if mode == "blank":
        chunks = re.split(r"\n\s*\n+", text)
        return [U.clean_paragraph(" ".join(c.split("\n"))) for c in chunks if c.strip()]

    if mode == "indent":
        paras, cur = [], []
        for line in lines:
            if not line.strip():
                if cur:
                    paras.append(" ".join(cur))
                    cur = []
                continue
            if re.match(r"^\s{1,}", line) and cur:
                paras.append(" ".join(cur))
                cur = [line.strip()]
            else:
                cur.append(line.strip())
        if cur:
            paras.append(" ".join(cur))
        return [U.clean_paragraph(p) for p in paras if p.strip()]

    # sentence mode: join everything, then break where a spoken line ends and
    # the line is visibly short (the classic sign of a paragraph's last line).
    lengths = [len(l.strip()) for l in lines if l.strip()]
    typical = sorted(lengths)[int(len(lengths) * 0.75)] if lengths else 60
    paras, cur = [], []
    for i, line in enumerate(lines):
        line = line.strip()
        if not line:
            continue
        cur.append(line)
        next_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
        ends = U.ends_sentence(line)
        short = len(line) < typical * 0.72
        next_is_dialogue = next_line.startswith(("\"", "“", "‘", "'"))
        if ends and (short or next_is_dialogue or not next_line):
            paras.append(" ".join(cur))
            cur = []
    if cur:
        paras.append(" ".join(cur))
    return [U.clean_paragraph(p) for p in paras if p.strip()]


def _detect_mode(pages):
    blanks = indents = total = 0
    for page in pages:
        raw = "\n".join(b.get("text", "") for b in page.get("blocks", []) if b.get("type") == "text")
        if not raw:
            continue
        total += 1
        if re.search(r"\n\s*\n", raw):
            blanks += 1
        if re.search(r"(?m)^[ \t]{2,}\S", raw):
            indents += 1
    if not total:
        return "sentence"
    if blanks / total >= 0.3:
        return "blank"
    if indents / total >= 0.2:
        return "indent"
    return "sentence"


def _structured_pages(pages):
    """Return (page_paragraphs, repeated_signatures)."""
    sig_counts = Counter()
    candidates = []
    for page in pages:
        h = page.get("height") or 0
        for b in page.get("blocks", []):
            if b.get("type") == "image":
                continue
            text = b.get("text", "")
            if not text.strip():
                continue
            bbox = b.get("bbox")
            zone = None
            if bbox and h:
                y0, y1 = bbox[1], bbox[3]
                if y1 <= h * _HEADER_ZONE:
                    zone = "head"
                elif y0 >= h * _FOOTER_ZONE:
                    zone = "foot"
            candidates.append((page, b, zone))
            if zone:
                sig_counts[_signature(text)] += 1

    threshold = max(2, int(len(pages) * 0.2))
    repeated = {s for s, n in sig_counts.items() if n >= threshold}
    out = defaultdict(list)
    for page, b, zone in candidates:
        text = b["text"]
        sig = _signature(text)
        number = page.get("page", 0)
        if zone and (sig in repeated or U.page_number_like(text)):
            continue
        # page numbers outside the geometric footer, e.g. short last block
        if U.page_number_like(text) and zone is not None:
            continue
        out[number].append(text)
    return out, repeated


def _text_pages(pages, mode):
    lines_by_page = {}
    for page in pages:
        raw = "\n".join(b.get("text", "") for b in page.get("blocks", [])
                        if b.get("type") in ("text", "paragraph"))
        lines_by_page[page.get("page", 0)] = raw.split("\n")
    cleaned, repeated = _drop_running_lines(list(lines_by_page.values()))
    out = {}
    for (number, _), lines in zip(lines_by_page.items(), cleaned):
        out[number] = _rebuild_paragraphs(lines, mode)
    return out, repeated


def _fuzzy_title_match(paragraph: str, title: str) -> bool:
    if _title_key(paragraph) == _title_key(title):
        return True
    a, b = _title_key(paragraph), _title_key(title)
    if not a or not b:
        return False
    if len(a) > len(b) * 1.4:
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.87


def _split_chapters(flat, toc, metadata):
    """flat: list of (page, paragraph). Returns (chapters, warnings)."""
    warnings = []
    if toc:
        found = []
        cursor = 0
        for title in toc:
            match_at = None
            for i in range(cursor, len(flat)):
                page, para = flat[i]
                if _fuzzy_title_match(para, title):
                    match_at = i
                    break
            if match_at is None:
                warnings.append(f"TOC title not found in OCR text: {title}")
                continue
            found.append((title, match_at))
            cursor = match_at + 1
        if found:
            chapters = []
            front = flat[:found[0][1]]
            if front:
                chapters.append({
                    "title": metadata.get("front_title", "সূচনা"),
                    "paragraphs": [p for _, p in front],
                    "page_start": front[0][0],
                    "page_end": front[-1][0],
                })
            for idx, (title, start) in enumerate(found):
                end = found[idx + 1][1] if idx + 1 < len(found) else len(flat)
                body = flat[start + 1:end]
                paras = [p for _, p in body if _title_key(p) != _title_key(title)]
                chapters.append({
                    "title": title,
                    "paragraphs": paras,
                    "page_start": flat[start][0],
                    "page_end": body[-1][0] if body else flat[start][0],
                })
            return chapters, warnings
        warnings.append("No TOC title matched; falling back to heading detection.")

    # no usable TOC: look for short standalone heading-like paragraphs
    headings = []
    for i, (page, para) in enumerate(flat):
        if not _is_heading_text(para):
            continue
        nxt = flat[i + 1][1] if i + 1 < len(flat) else ""
        if nxt and U.ends_sentence(nxt):
            headings.append(i)
    if len(headings) > max(2, len(flat) // 120):
        warnings.append(f"heading detection found {len(headings)} candidates; "
                        "pass --toc for reliable chapter splits")
    chapters = []
    if headings:
        front = flat[:headings[0]]
        if front and any(U.ends_sentence(p) for _, p in front):
            chapters.append({"title": metadata.get("front_title", "সূচনা"),
                             "paragraphs": [p for _, p in front],
                             "page_start": front[0][0], "page_end": front[-1][0]})
        for idx, h in enumerate(headings):
            end = headings[idx + 1] if idx + 1 < len(headings) else len(flat)
            body = flat[h + 1:end]
            if not body:
                continue
            chapters.append({
                "title": U.normalize_line(flat[h][1]),
                "paragraphs": [p for _, p in body],
                "page_start": flat[h][0],
                "page_end": body[-1][0],
            })
        if chapters:
            return chapters, warnings

    chapters = [{
        "title": metadata.get("title") or "মূল পাঠ",
        "paragraphs": [p for _, p in flat],
        "page_start": flat[0][0] if flat else 0,
        "page_end": flat[-1][0] if flat else 0,
    }]
    return chapters, warnings


def _merge_page_fragments(flat):
    """Join paragraphs broken across a page boundary."""
    if not flat:
        return flat
    merged = [list(flat[0])]
    for page, para in flat[1:]:
        prev_page, prev = merged[-1]
        if (page != prev_page and not U.ends_sentence(prev)
                and re.search(r"[,;:\-–—‘“]$", prev) is None
                and len(prev) > 20 and not prev.endswith("-")):
            merged[-1] = [prev_page, prev + " " + para]
            continue
        if prev.endswith("-") and page != prev_page:
            merged[-1] = [prev_page, prev[:-1] + para]
            continue
        merged.append([page, para])
    return [(p, t) for p, t in merged]


def _declared_pages(pages):
    """DOCX exports already have reliable paragraphs; no need to rebuild."""
    out = defaultdict(list)
    for page in pages:
        if not page.get("meta", {}).get("structured"):
            return None
        for b in page.get("blocks", []):
            if b.get("type") == "paragraph" and b.get("text", "").strip():
                out[page.get("page", 0)].append(b["text"])
    return out


def assemble(pages, metadata=None, toc=None, mode="auto", front_title="সূচনা"):
    metadata = dict(metadata or {})
    metadata.setdefault("title", "অনামি বই")
    if not pages:
        raise SystemExit("no OCR pages to assemble")

    pages = sorted(pages, key=lambda p: p.get("page", 0))
    declared = _declared_pages(pages)
    structured = any(
        b.get("bbox") for p in pages for b in p.get("blocks", [])
        if b.get("type") in ("text", "paragraph")
    )
    warnings = []
    if declared is not None:
        by_page, repeated = declared, set()
        warnings.append("using paragraph breaks from the DOCX export")
    elif structured:
        by_page, repeated = _structured_pages(pages)
        if repeated:
            warnings.append(f"dropped {len(repeated)} repeated header/footer signatures")
    else:
        if mode == "auto":
            mode = _detect_mode(pages)
        by_page, repeated = _text_pages(pages, mode)
        warnings.append(f"paragraph mode: {mode}")
        if repeated:
            warnings.append(f"dropped {len(repeated)} repeated header/footer signatures")

    flat = []
    for page in pages:
        number = page.get("page", 0)
        for para in by_page.get(number, []):
            para = U.clean_paragraph(para)
            if para:
                flat.append((number, para))
    flat = _merge_page_fragments(flat)

    chapters, chap_warnings = _split_chapters(flat, toc or [], metadata)
    warnings.extend(chap_warnings)

    total_paras = sum(len(c["paragraphs"]) for c in chapters)
    if total_paras == 0:
        raise SystemExit("assembled 0 paragraphs; check the OCR output")

    book = {
        "metadata": metadata,
        "chapters": chapters,
        "source": {
            "provider": pages[0].get("provider", "unknown"),
            "pages": len(pages),
            "paragraphs": total_paras,
        },
        "warnings": warnings,
    }
    return book
