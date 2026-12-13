"""Offline Tesseract OCR provider (Bengali).

Useful when there is no API key or no network. Requires:
  brew install tesseract tesseract-lang
and a Bengali traineddata (``ben``). You can also point TESSDATA_PREFIX at a
folder containing ``ben.traineddata``.
"""
from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import sys

from . import base


def _tesseract_bin():
    exe = shutil.which("tesseract")
    if not exe:
        raise RuntimeError(
            "tesseract not found. Install with: brew install tesseract tesseract-lang"
        )
    return exe


def _parse_tsv(tsv_text: str, page_no: int, source: str):
    reader = csv.DictReader(io.StringIO(tsv_text), delimiter="\t")
    paragraphs = {}
    for row in reader:
        try:
            level = int(row.get("level") or 0)
        except ValueError:
            continue
        if level != 5:
            continue
        text = (row.get("text") or "").strip()
        if not text:
            continue
        key = (int(row["block_num"]), int(row["par_num"]))
        line_key = int(row["line_num"])
        paragraphs.setdefault(key, {"lines": {}, "left": [], "top": [], "right": [], "bottom": [], "conf": []})
        p = paragraphs[key]
        p["lines"].setdefault(line_key, []).append(text)
        left, top = int(row["left"]), int(row["top"])
        w, h = int(row["width"]), int(row["height"])
        p["left"].append(left)
        p["top"].append(top)
        p["right"].append(left + w)
        p["bottom"].append(top + h)
        try:
            p["conf"].append(float(row["conf"]))
        except ValueError:
            pass

    blocks = []
    for key in sorted(paragraphs):
        p = paragraphs[key]
        lines = [" ".join(words) for _, words in sorted(p["lines"].items())]
        text = "\n".join(lines).strip()
        if not text:
            continue
        conf = round(sum(p["conf"]) / len(p["conf"]), 1) if p["conf"] else None
        blocks.append({
            "type": "paragraph",
            "text": text,
            "bbox": [min(p["left"]), min(p["top"]), max(p["right"]), max(p["bottom"])],
            "confidence": conf,
        })
    blocks.sort(key=lambda b: (round(b["bbox"][1] / 20), b["bbox"][0]))
    return base.page_doc(page_no, "tesseract", blocks, meta={"source": os.path.basename(source)})


def ocr(input_path: str, out_dir: str, lang: str = "ben", psm: int = 3,
        dpi: int = 300, tessdata: str = None, force: bool = False):
    exe = _tesseract_bin()
    os.makedirs(out_dir, exist_ok=True)
    env = dict(os.environ)
    if tessdata:
        env["TESSDATA_PREFIX"] = tessdata

    if os.path.isdir(input_path):
        images = base.list_images(input_path)
    elif input_path.lower().endswith(".pdf"):
        images = base.render_pdf(input_path, os.path.join(out_dir, "_images"), dpi=dpi)
    else:
        images = [input_path]
    if not images:
        raise SystemExit(f"no images found in {input_path}")

    written = 0
    for i, img in enumerate(images, 1):
        out = os.path.join(out_dir, f"p{i:03d}.json")
        if os.path.exists(out) and not force:
            continue
        cmd = [exe, img, "stdout", "-l", lang, "--psm", str(psm), "tsv"]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if proc.returncode != 0:
            print(f"  p{i:03d} tesseract failed: {proc.stderr.strip()[:200]}", file=sys.stderr)
            continue
        doc = _parse_tsv(proc.stdout, i, img)
        base.write_json(out, doc)
        written += 1
        print(f"  p{i:03d} {len(doc['blocks'])} paragraphs", flush=True)

    base.write_json(os.path.join(out_dir, "manifest.json"), {
        "provider": "tesseract", "source": os.path.basename(input_path),
        "pages": len(images), "written": written, "language": lang,
    })
    print(f"tesseract: {written} pages written to {out_dir}")
    return out_dir
