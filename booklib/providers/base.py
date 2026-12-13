"""Shared page-image helpers for OCR providers."""
from __future__ import annotations

import json
import os
import re
import tempfile

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def natural_key(name: str):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", os.path.basename(name))]


def list_images(folder: str):
    return sorted(
        (os.path.join(folder, f) for f in os.listdir(folder)
         if os.path.splitext(f)[1].lower() in IMAGE_EXTS),
        key=natural_key,
    )


def render_pdf(pdf_path: str, out_dir: str, dpi: int = 300, fmt: str = "png"):
    """Rasterise every PDF page. Returns list of image paths.

    Uses PyMuPDF (``pymupdf`` or the older ``fitz`` import).
    """
    try:
        import pymupdf as fitz  # type: ignore
    except ImportError:
        try:
            import fitz  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "PDF input needs PyMuPDF. Install with: "
                "python3 -m pip install pymupdf  (or use a folder of images)"
            ) from exc
    os.makedirs(out_dir, exist_ok=True)
    doc = fitz.open(pdf_path)
    out = []
    for i, page in enumerate(doc, 1):
        path = os.path.join(out_dir, f"p{i:03d}.{fmt}")
        out.append(path)
        if os.path.exists(path):
            continue
        pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB)
        if fmt == "jpg":
            pix.save(path, jpg_quality=90)
        else:
            pix.save(path)
    return out


def page_doc(number: int, provider: str, blocks, width=None, height=None, meta=None):
    return {
        "page": number,
        "provider": provider,
        "width": width,
        "height": height,
        "blocks": blocks,
        "meta": meta or {},
    }


def write_json(path: str, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_pages(folder: str):
    pages = []
    for name in sorted(os.listdir(folder), key=natural_key):
        if not name.endswith(".json") or name == "manifest.json":
            continue
        pages.append(read_json(os.path.join(folder, name)))
    pages.sort(key=lambda p: p.get("page", 0))
    return pages


def temp_dir(prefix="vflatbn-"):
    return tempfile.mkdtemp(prefix=prefix)
