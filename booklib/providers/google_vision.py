"""Google Cloud Vision OCR provider (DOCUMENT_TEXT_DETECTION).

This is the batch, scriptable version of the OCR behind Google Lens:
one API call per page, paragraph/line geometry returned, no tapping.

Setup (one time):
  1. Enable the Cloud Vision API in a Google Cloud project.
  2. Create an API key (APIs & Services -> Credentials -> API key).
  3. export GOOGLE_VISION_API_KEY="..."
Free tier: 1,000 pages/month for document text detection.
"""
from __future__ import annotations

import base64
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import base

ENDPOINT = "https://vision.googleapis.com/v1/images:annotate"
RETRY_STATUS = {429, 500, 502, 503, 504}
BREAKS = {"SPACE", "SURE_SPACE", "EOL_SURE_SPACE", "LINE_BREAK", "HYPHEN"}


class VisionError(RuntimeError):
    pass


def _api_key(explicit=None) -> str:
    for name in ("GOOGLE_VISION_API_KEY", "GOOGLE_CLOUD_VISION_KEY", "GOOGLE_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value.strip()
    if explicit:
        return explicit.strip()
    raise VisionError(
        "No Google Vision API key. Set GOOGLE_VISION_API_KEY, or pass --api-key.\n"
        "Create one at https://console.cloud.google.com/apis/credentials "
        "(enable 'Cloud Vision API' first)."
    )


def _token() -> str:
    return (os.environ.get("GOOGLE_ACCESS_TOKEN") or "").strip()


def _bbox(box):
    if not box or "vertices" not in box:
        return None
    xs, ys = [], []
    for v in box["vertices"]:
        xs.append(float(v.get("x", 0)))
        ys.append(float(v.get("y", 0)))
    return [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]


def _paragraph_text(paragraph):
    parts = []
    confs = []
    for word in paragraph.get("words", []):
        text = "".join(sym.get("text", "") for sym in word.get("symbols", []))
        parts.append(text)
        if "confidence" in word:
            confs.append(float(word["confidence"]))
        brk = ""
        symbols = word.get("symbols") or []
        if symbols:
            brk = (symbols[-1].get("property", {}) or {}).get("detectedBreak", {}).get("type", "")
        if brk in BREAKS:
            parts.append(" ")
    text = "".join(parts).strip()
    text = text.replace(" \u09bc", "\u09bc")  # nukta never stands alone
    conf = round(sum(confs) / len(confs), 3) if confs else None
    return text, conf


def parse_response(payload: dict, page_no: int, source: str) -> dict:
    responses = payload.get("responses") or []
    if not responses:
        raise VisionError("empty Vision response")
    res = responses[0]
    if res.get("error"):
        err = res["error"]
        raise VisionError(f"{err.get('code')} {err.get('message')}")
    annotation = res.get("fullTextAnnotation") or {}
    pages = annotation.get("pages") or []
    blocks_out = []
    width = height = None
    if pages:
        page = pages[0]
        width, height = page.get("width"), page.get("height")
        for block in page.get("blocks", []):
            kind = block.get("blockType", "TEXT")
            box = _bbox(block.get("boundingBox"))
            if kind != "TEXT":
                blocks_out.append({"type": "image", "text": "", "bbox": box})
                continue
            for para in block.get("paragraphs", []):
                text, conf = _paragraph_text(para)
                if not text:
                    continue
                pbox = _bbox(para.get("boundingBox")) or box
                blocks_out.append({
                    "type": "paragraph",
                    "text": text,
                    "bbox": pbox,
                    "confidence": conf,
                })
    if not blocks_out and annotation.get("text"):
        blocks_out = [{"type": "paragraph", "text": annotation["text"], "bbox": None}]
    return base.page_doc(page_no, "google", blocks_out, width, height,
                         {"source": os.path.basename(source), "language": "bn"})


def _request(image_bytes: bytes, api_key: str, token: str, lang: str, timeout=90):
    req = {
        "requests": [{
            "image": {"content": base64.b64encode(image_bytes).decode("ascii")},
            "features": [{"type": "DOCUMENT_TEXT_DETECTION"}],
            "imageContext": {"languageHints": [lang]},
        }]
    }
    url = ENDPOINT
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    else:
        url += "?key=" + urllib.parse.quote(api_key)
    data = json.dumps(req).encode("utf-8")
    return urllib.request.Request(url, data=data, headers=headers, method="POST")


def ocr_image(path: str, page_no: int, api_key: str, token: str, lang: str,
              retries: int = 5) -> dict:
    with open(path, "rb") as f:
        image_bytes = f.read()
    last = None
    for attempt in range(retries):
        try:
            req = _request(image_bytes, api_key, token, lang)
            with urllib.request.urlopen(req, timeout=120) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            return parse_response(payload, page_no, path)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            msg = body
            try:
                msg = json.loads(body)["error"]["message"]
            except Exception:
                pass
            last = f"HTTP {exc.code}: {msg}"
            if exc.code == 403:
                raise VisionError(
                    "Google denied the request (403). Check that the Vision API is enabled, "
                    "billing is active, and the key has no application restriction.\n" + msg
                )
            if exc.code == 400:
                raise VisionError("Google rejected the request (400): " + msg)
            if exc.code not in RETRY_STATUS:
                raise VisionError(last)
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            last = f"{type(exc).__name__}: {exc}"
        if attempt < retries - 1:
            time.sleep(min(30, 2 ** attempt) + random.random())
    raise VisionError(f"gave up after {retries} attempts ({last})")


def ocr(input_path: str, out_dir: str, api_key=None, token=None, lang="bn",
        dpi=300, workers=4, limit=None, force=False):
    token = token or _token()
    api_key = (api_key or "") if token else _api_key(api_key)
    os.makedirs(out_dir, exist_ok=True)

    if os.path.isdir(input_path):
        images = base.list_images(input_path)
        if not images:
            raise SystemExit(f"no images found in {input_path}")
    elif input_path.lower().endswith(".pdf"):
        images = base.render_pdf(input_path, os.path.join(out_dir, "_images"), dpi=dpi)
    else:
        images = [input_path]

    if limit:
        images = images[:limit]

    todo = []
    for i, img in enumerate(images, 1):
        out = os.path.join(out_dir, f"p{i:03d}.json")
        if os.path.exists(out) and not force:
            continue
        todo.append((img, i, out))

    print(f"Google Vision: {len(images)} pages, {len(todo)} to do, {workers} workers")
    if not todo:
        print("nothing to do (use --force to redo)")
        return out_dir

    ok = failed = 0
    started = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(ocr_image, img, no, api_key, token, lang): (img, no, out)
            for img, no, out in todo
        }
        for done, fut in enumerate(as_completed(futures), 1):
            img, no, out = futures[fut]
            try:
                doc = fut.result()
                base.write_json(out, doc)
                ok += 1
                print(f"  p{no:03d} {len(doc['blocks'])} blocks "
                      f"[{done}/{len(todo)} {time.time() - started:.0f}s]", flush=True)
            except Exception as exc:
                failed += 1
                print(f"  p{no:03d} FAILED: {exc}", file=sys.stderr, flush=True)
                if isinstance(exc, VisionError) and "403" in str(exc):
                    break

    manifest = {
        "provider": "google",
        "source": os.path.basename(input_path),
        "pages": len(images),
        "completed": ok,
        "failed": failed,
        "language": lang,
        "finished": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    base.write_json(os.path.join(out_dir, "manifest.json"), manifest)
    print(f"done: {ok} pages, {failed} failed")
    return out_dir
