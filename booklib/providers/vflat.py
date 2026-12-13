"""Import text exports produced by the vFlat Scan app.

vFlat has no API: you run OCR in the app, export TXT/DOCX/ZIP, then this
module turns those exports into the pipeline's page JSON. Pull the exports
first with ``python3 pipeline.py pull`` (ADB over USB), or copy them by hand.

Supported files:
  * .txt   one file per page, or one big file split by form feed / page markers
  * .docx  paragraphs preserved; explicit and rendered page breaks honoured
  * .zip   unpacked and read recursively
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET

from . import base

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_PAGE_MARKER = re.compile(
    r"^\s*(?:[-=*]{2,}\s*)?(?:page|পৃষ্ঠা|পৃষ্ঠা\s*নং)\s*[-:#]?\s*[0-9০-৯]+\s*(?:[-=*]{2,})?\s*$",
    re.IGNORECASE,
)


def _docx_pages(path: str):
    """Return a list of pages, each a list of paragraph strings."""
    with zipfile.ZipFile(path) as z:
        try:
            xml = z.read("word/document.xml")
        except KeyError:
            raise ValueError(f"{path}: not a Word document")
    root = ET.fromstring(xml)
    pages = []
    paras = []
    buf = []

    def flush_para():
        text = "".join(buf).strip()
        buf.clear()
        if text:
            paras.append(re.sub(r"[ \t]+", " ", text))

    def flush_page():
        nonlocal paras
        flush_para()
        if paras:
            pages.append(paras)
        paras = []

    for p in root.iter(W + "p"):
        for node in p.iter():
            tag = node.tag
            if tag == W + "t":
                if node.text:
                    buf.append(node.text)
            elif tag == W + "tab":
                buf.append(" ")
            elif tag in (W + "br", W + "cr"):
                if node.get(W + "type") == "page":
                    flush_page()
                else:
                    buf.append("\n")
            elif tag == W + "lastRenderedPageBreak":
                flush_page()
        flush_para()
    flush_page()
    return pages


def _split_txt(text: str):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if "\f" in text:
        return [chunk for chunk in text.split("\f") if chunk.strip()]
    lines = text.split("\n")
    chunks, current, started = [], [], False
    for line in lines:
        if _PAGE_MARKER.match(line):
            if started and current:
                chunks.append("\n".join(current))
                current = []
            started = True
            continue
        current.append(line)
    if current:
        chunks.append("\n".join(current))
    return chunks if len(chunks) > 1 else [text]


def _read_text(path: str):
    for enc in ("utf-8-sig", "utf-16", "utf-8", "cp1252"):
        try:
            with open(path, "r", encoding=enc) as f:
                data = f.read()
            if enc != "utf-8-sig":
                # reject decodings that produced replacement characters
                if data.count("\ufffd") > max(3, len(data) * 0.001):
                    continue
            return data
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ValueError(f"{path}: could not decode text")


def import_path(input_path: str, out_dir: str, force: bool = False):
    os.makedirs(out_dir, exist_ok=True)
    files = []
    if os.path.isdir(input_path):
        for name in sorted(os.listdir(input_path), key=base.natural_key):
            full = os.path.join(input_path, name)
            if os.path.isfile(full) and os.path.splitext(name)[1].lower() in (".txt", ".docx", ".zip"):
                files.append(full)
        for name in sorted(os.listdir(input_path), key=base.natural_key):
            full = os.path.join(input_path, name)
            if os.path.isdir(full):
                files.extend(
                    os.path.join(full, f) for f in sorted(os.listdir(full), key=base.natural_key)
                    if os.path.splitext(f)[1].lower() in (".txt", ".docx", ".zip")
                )
    else:
        files = [input_path]
    if not files:
        raise SystemExit(f"no .txt/.docx/.zip exports found in {input_path}")

    tmp_dirs = []
    expanded = []
    for f in files:
        if f.lower().endswith(".zip"):
            d = tempfile.mkdtemp(prefix="vflat-export-")
            tmp_dirs.append(d)
            with zipfile.ZipFile(f) as z:
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    target = os.path.join(d, os.path.basename(info.filename))
                    with z.open(info) as src, open(target, "wb") as dst:
                        dst.write(src.read())
            for n in sorted(os.listdir(d), key=base.natural_key):
                if os.path.splitext(n)[1].lower() in (".txt", ".docx"):
                    expanded.append(os.path.join(d, n))
        else:
            expanded.append(f)

    page_no = 0
    written = 0
    for f in expanded:
        if f.lower().endswith(".docx"):
            units = _docx_pages(f)
            structured = True
        else:
            units = _split_txt(_read_text(f))
            structured = False
        for unit in units:
            page_no += 1
            out = os.path.join(out_dir, f"p{page_no:03d}.json")
            if os.path.exists(out) and not force:
                continue
            if structured:
                blocks = [{"type": "paragraph", "text": t, "bbox": None}
                          for t in unit if t.strip()]
            else:
                blocks = [{"type": "text", "text": unit, "bbox": None}]
            doc = base.page_doc(page_no, "vflat", blocks,
                                meta={"source": os.path.basename(f), "structured": structured})
            base.write_json(out, doc)
            written += 1
            print(f"  p{page_no:03d} <- {os.path.basename(f)} "
                  f"({len(blocks)} block{'s' if len(blocks) != 1 else ''})")

    manifest = {
        "provider": "vflat",
        "source": os.path.basename(os.path.abspath(input_path)),
        "files": len(expanded),
        "pages": page_no,
        "written": written,
    }
    base.write_json(os.path.join(out_dir, "manifest.json"), manifest)
    print(f"imported {page_no} pages ({written} new) into {out_dir}")

    for d in tmp_dirs:
        try:
            for n in os.listdir(d):
                os.remove(os.path.join(d, n))
            os.rmdir(d)
        except OSError:
            pass
    return out_dir
