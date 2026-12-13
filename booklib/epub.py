"""Build a valid, reflowable EPUB 3 from the assembled book JSON.

No third-party dependencies. Optionally embeds Noto Serif Bengali so the book
looks the same in readers that ship without a Bengali font.
"""
from __future__ import annotations

import datetime
import html
import os
import re
import shutil
import uuid
import zipfile
import xml.etree.ElementTree as ET

DEFAULT_FONT_DIRS = [
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts"),
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                 "vol34", "epub", "fonts"),
]
FONT_FILES = ("NotoSerifBengali-Regular.ttf", "NotoSerifBengali-Bold.ttf")

CSS = """@charset "utf-8";
@font-face { font-family: "Noto Serif Bengali"; font-weight: normal; font-style: normal;
  src: url("../fonts/NotoSerifBengali-Regular.ttf") format("truetype"); }
@font-face { font-family: "Noto Serif Bengali"; font-weight: bold; font-style: normal;
  src: url("../fonts/NotoSerifBengali-Bold.ttf") format("truetype"); }

html { font-size: 100%; }
body {
  font-family: "Noto Serif Bengali", "Noto Sans Bengali", "Shonar Bangla", serif;
  line-height: 1.8; margin: 0; padding: 0; text-align: justify;
  hyphens: none; -webkit-hyphens: none; font-kerning: normal;
  word-break: normal; overflow-wrap: break-word;
}
h1 { font-size: 1.6em; font-weight: bold; text-align: center;
  line-height: 1.35; margin: 1.4em 0 0.8em; page-break-after: avoid; break-after: avoid; }
.subtitle { text-align: center; font-size: 0.95em; opacity: 0.75; margin: -0.3em 0 2em; }
p { margin: 0; text-indent: 1.4em; orphans: 2; widows: 2; }
p.first { text-indent: 0; }
p + p { margin-top: 0.3em; }
p.sep { text-align: center; text-indent: 0; margin: 1em 0; letter-spacing: 0.25em; }
figure.illustration { margin: 1.2em auto 1.6em; text-align: center;
  page-break-inside: avoid; break-inside: avoid; }
figure.illustration img { max-width: 100%; height: auto; }

.titlepage { text-align: center; margin-top: 12%; }
.titlepage .series { font-size: 1.05em; opacity: 0.85; letter-spacing: 0.04em; }
.titlepage .booktitle { font-size: 2.4em; font-weight: bold; margin: 0.35em 0 0.2em; line-height: 1.25; }
.titlepage .author { font-size: 1.3em; margin-top: 2.2em; }
.titlepage .publisher { font-size: 1em; margin-top: 3em; opacity: 0.85; }
.titlepage .isbn { font-size: 0.85em; opacity: 0.65; margin-top: 0.4em; }
.colophon { font-size: 0.95em; text-align: center; margin-top: 14%; line-height: 1.9; }
.colophon h1 { font-size: 1.15em; }
.colophon .small { font-size: 0.85em; opacity: 0.75; }
.cover { text-align: center; margin: 0; padding: 0; }
.cover img { max-width: 100%; height: auto; }
"""


def _esc(text: str) -> str:
    return html.escape(text or "", quote=False)


def _xhtml(title: str, body: str, extra_class: str = "") -> str:
    cls = f' class="{extra_class}"' if extra_class else ""
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="bn" lang="bn">
<head>
<meta charset="utf-8"/>
<title>{_esc(title)}</title>
<link rel="stylesheet" type="text/css" href="../styles/book.css"/>
</head>
<body{cls}>
{body}
</body>
</html>
"""


def _find_fonts(font_dir=None):
    candidates = [font_dir] if font_dir else []
    candidates += DEFAULT_FONT_DIRS
    for d in candidates:
        if d and all(os.path.exists(os.path.join(d, f)) for f in FONT_FILES):
            return d
    return None


def _cover_body(metadata):
    parts = ['<div class="titlepage">']
    if metadata.get("series"):
        parts.append(f'<div class="series">{_esc(metadata["series"])}</div>')
    parts.append(f'<div class="booktitle">{_esc(metadata.get("title", ""))}</div>')
    if metadata.get("subtitle"):
        parts.append(f'<div class="subtitle">{_esc(metadata["subtitle"])}</div>')
    if metadata.get("author"):
        parts.append(f'<div class="author">{_esc(metadata["author"])}</div>')
    if metadata.get("publisher"):
        parts.append(f'<div class="publisher">{_esc(metadata["publisher"])}</div>')
    if metadata.get("isbn"):
        parts.append(f'<div class="isbn">ISBN {_esc(metadata["isbn"])}</div>')
    parts.append("</div>")
    return "\n".join(parts)


def _titlepage_body(metadata):
    parts = ['<div class="titlepage">']
    for key, cls in (("series", "series"), ("title", "booktitle"),
                     ("subtitle", "subtitle"), ("author", "author"),
                     ("publisher", "publisher"), ("isbn", "isbn")):
        value = metadata.get(key)
        if value:
            prefix = "ISBN " if key == "isbn" else ""
            parts.append(f'<div class="{cls}">{prefix}{_esc(value)}</div>')
    if metadata.get("description"):
        parts.append(f'<p style="margin-top:2.5em;text-indent:0;">{_esc(metadata["description"])}</p>')
    parts.append("</div>")
    return "\n".join(parts)


def _chapter_body(chapter):
    body = ['<section class="chapter" epub:type="chapter">']
    body.append(f'<h1>{_esc(chapter["title"])}</h1>')
    if chapter.get("first_pub"):
        body.append(f'<div class="subtitle">প্রথম প্রকাশ: {_esc(chapter["first_pub"])}</div>')
    for img in chapter.get("images", []):
        body.append(f'<figure class="illustration"><img src="../images/{_esc(img)}" alt=""/></figure>')
    wrote_para = False
    for para in chapter.get("paragraphs", []):
        p = (para or "").strip()
        if not p:
            continue
        if p.strip("*—–-•· ") == "" and any(c in p for c in "*—–•·"):
            body.append(f'<p class="sep">{_esc(p)}</p>')
            continue
        cls = ' class="first"' if not wrote_para else ""
        body.append(f"<p{cls}>{_esc(p)}</p>")
        wrote_para = True
    body.append("</section>")
    return "\n".join(body)


def _ncx(book, uid):
    points = []
    order = 1
    for idx, ch in enumerate(book["chapters"], 1):
        points.append(
            f'<navPoint id="np{order}" playOrder="{order}">'
            f'<navLabel><text>{_esc(ch["title"])}</text></navLabel>'
            f'<content src="text/story{idx}.xhtml"/></navPoint>'
        )
        order += 1
    return f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1" xml:lang="bn">
<head>
<meta name="dtb:uid" content="{uid}"/>
<meta name="dtb:depth" content="1"/>
<meta name="dtb:totalPageCount" content="0"/>
<meta name="dtb:maxPageNumber" content="0"/>
</head>
<docTitle><text>{_esc(book["metadata"].get("title", ""))}</text></docTitle>
<navMap>{"".join(points)}</navMap>
</ncx>
"""


def build(book, out_path, cover=None, images_dir=None, font_dir=None,
          split_chars=240_000, modified=None):
    metadata = dict(book.get("metadata") or {})
    metadata.setdefault("title", "অনামি বই")
    metadata.setdefault("language", "bn")
    chapters = [c for c in book.get("chapters", []) if c.get("paragraphs")]
    if not chapters:
        raise SystemExit("book has no paragraphs to build")

    tmp = out_path + ".build"
    if os.path.exists(tmp):
        shutil.rmtree(tmp)
    for sub in ("META-INF", "OEBPS/text", "OEBPS/styles", "OEBPS/images", "OEBPS/fonts"):
        os.makedirs(os.path.join(tmp, sub))

    with open(os.path.join(tmp, "mimetype"), "w", encoding="ascii") as f:
        f.write("application/epub+zip")
    with open(os.path.join(tmp, "META-INF", "container.xml"), "w", encoding="utf-8") as f:
        f.write("""<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
""")
    with open(os.path.join(tmp, "OEBPS", "styles", "book.css"), "w", encoding="utf-8") as f:
        f.write(CSS)

    fonts = _find_fonts(font_dir)
    if fonts:
        for name in FONT_FILES:
            shutil.copy(os.path.join(fonts, name), os.path.join(tmp, "OEBPS/fonts", name))

    images = []
    cover_name = None
    if cover and os.path.exists(cover):
        cover_name = "cover" + os.path.splitext(cover)[1].lower()
        shutil.copy(cover, os.path.join(tmp, "OEBPS/images", cover_name))
        images.append((cover_name, "image/jpeg" if cover_name.endswith((".jpg", ".jpeg")) else "image/png"))
    for ch in chapters:
        for img in ch.get("images", []):
            src = os.path.join(images_dir or "", img)
            if not os.path.exists(src):
                continue
            dst = os.path.basename(img)
            shutil.copy(src, os.path.join(tmp, "OEBPS/images", dst))
            mt = "image/png" if dst.lower().endswith(".png") else "image/jpeg"
            if (dst, mt) not in images:
                images.append((dst, mt))

    cover_body = ('<div class="cover"><img src="../images/%s" alt="%s"/></div>'
                  % (_esc(cover_name), _esc(metadata["title"]))) if cover_name else _cover_body(metadata)
    with open(os.path.join(tmp, "OEBPS/text/cover.xhtml"), "w", encoding="utf-8") as f:
        f.write(_xhtml("প্রচ্ছদ", cover_body, "cover"))
    with open(os.path.join(tmp, "OEBPS/text/titlepage.xhtml"), "w", encoding="utf-8") as f:
        f.write(_xhtml(metadata["title"], _titlepage_body(metadata)))

    manifest = []
    spine = []
    for idx, ch in enumerate(chapters, 1):
        filename = f"story{idx}.xhtml"
        with open(os.path.join(tmp, "OEBPS/text", filename), "w", encoding="utf-8") as f:
            f.write(_xhtml(ch["title"], _chapter_body(ch)))
        manifest.append(f'<item id="story{idx}" href="text/{filename}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="story{idx}"/>')

    colophon = metadata.get("colophon") or [
        "এই ই-বুকটি মূল গ্রন্থের স্ক্যান থেকে স্বয়ংক্রিয় পাঠ্য-শনাক্তকরণ (OCR) ও "
        "পুনর্বিন্যাসের মাধ্যমে তৈরি।",
    ]
    col = ['<div class="colophon">', "<h1>গ্রন্থস্বত্ব</h1>"]
    for line in colophon:
        col.append(f"<p>{_esc(line)}</p>")
    col.append('<p class="small">OCR: ' + _esc(metadata.get("ocr_note", "স্বয়ংক্রিয়")) + "</p>")
    col.append("</div>")
    with open(os.path.join(tmp, "OEBPS/text/colophon.xhtml"), "w", encoding="utf-8") as f:
        f.write(_xhtml("গ্রন্থস্বত্ব", "\n".join(col)))

    nav_items = ['<li><a href="text/cover.xhtml">প্রচ্ছদ</a></li>',
                 '<li><a href="text/titlepage.xhtml">শিরোনাম</a></li>']
    for idx, ch in enumerate(chapters, 1):
        nav_items.append(f'<li><a href="text/story{idx}.xhtml">{_esc(ch["title"])}</a></li>')
    nav_items.append('<li><a href="text/colophon.xhtml">গ্রন্থস্বত্ব</a></li>')
    nav = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="bn" lang="bn">
<head><meta charset="utf-8"/><title>সূচিপত্র</title></head>
<body>
<nav epub:type="toc" id="toc"><h1>সূচিপত্র</h1><ol>{"".join(nav_items)}</ol></nav>
<nav epub:type="landmarks" hidden="hidden"><ol>
<li><a epub:type="cover" href="text/cover.xhtml">প্রচ্ছদ</a></li>
<li><a epub:type="bodymatter" href="text/story1.xhtml">প্রথম অধ্যায়</a></li>
</ol></nav>
</body></html>
"""
    with open(os.path.join(tmp, "OEBPS/nav.xhtml"), "w", encoding="utf-8") as f:
        f.write(nav)

    seed = f'{metadata.get("title", "")}|{metadata.get("author", "")}|{len(chapters)}'
    uid = "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, seed))
    with open(os.path.join(tmp, "OEBPS/toc.ncx"), "w", encoding="utf-8") as f:
        f.write(_ncx(book, uid))

    manifest += [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="styles/book.css" media-type="text/css"/>',
        '<item id="cover" href="text/cover.xhtml" media-type="application/xhtml+xml"/>',
        '<item id="titlepage" href="text/titlepage.xhtml" media-type="application/xhtml+xml"/>',
        '<item id="colophon" href="text/colophon.xhtml" media-type="application/xhtml+xml"/>',
    ]
    if fonts:
        manifest.append('<item id="font1" href="fonts/NotoSerifBengali-Regular.ttf" media-type="font/ttf"/>')
        manifest.append('<item id="font2" href="fonts/NotoSerifBengali-Bold.ttf" media-type="font/ttf"/>')
    for fn, mt in images:
        iid = "img_" + re.sub(r"[^A-Za-z0-9_]", "_", fn)
        props = ' properties="cover-image"' if fn == cover_name else ""
        manifest.append(f'<item id="{iid}" href="images/{fn}" media-type="{mt}"{props}/>')

    spine = ['<itemref idref="cover"/>', '<itemref idref="titlepage"/>'] + spine
    spine.append('<itemref idref="colophon"/>')

    meta_extra = []
    if metadata.get("series"):
        meta_extra.append(
            f'<meta property="belongs-to-collection" id="series">{_esc(metadata["series"])}</meta>'
            '<meta refines="#series" property="collection-type">series</meta>')
        if metadata.get("series_index"):
            meta_extra.append(
                f'<meta refines="#series" property="group-position">'
                f'{_esc(str(metadata["series_index"]))}</meta>')
    if cover_name:
        meta_extra.append(f'<meta name="cover" content="img_{re.sub(r"[^A-Za-z0-9_]", "_", cover_name)}"/>')
    for subject in (metadata.get("subjects") or []):
        meta_extra.append(f"<dc:subject>{_esc(subject)}</dc:subject>")
    if metadata.get("description"):
        meta_extra.append(f'<dc:description>{_esc(metadata["description"])}</dc:description>')
    if metadata.get("rights"):
        meta_extra.append(f'<dc:rights>{_esc(metadata["rights"])}</dc:rights>')

    stamp = modified or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    publisher = metadata.get("publisher") or ""
    publisher_element = f"<dc:publisher>{_esc(publisher)}</dc:publisher>" if publisher.strip() else ""
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{_esc(metadata.get("language", "bn"))}">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="bookid">{uid}</dc:identifier>
<dc:title id="title">{_esc(metadata["title"])}</dc:title>
<dc:creator>{_esc(metadata.get("author", ""))}</dc:creator>
<dc:language>{_esc(metadata.get("language", "bn"))}</dc:language>
{publisher_element}
<dc:date>{_esc(metadata.get("date") or datetime.date.today().isoformat())}</dc:date>
{chr(10).join(meta_extra)}
<meta property="dcterms:modified">{stamp}</meta>
</metadata>
<manifest>
{chr(10).join(manifest)}
</manifest>
<spine toc="ncx">
{chr(10).join(spine)}
</spine>
</package>
"""
    with open(os.path.join(tmp, "OEBPS/content.opf"), "w", encoding="utf-8") as f:
        f.write(opf)

    if os.path.exists(out_path):
        os.remove(out_path)
    with zipfile.ZipFile(out_path, "w") as z:
        z.write(os.path.join(tmp, "mimetype"), "mimetype", compress_type=zipfile.ZIP_STORED)
        for root, _, files in os.walk(tmp):
            for fn in files:
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, tmp)
                if rel == "mimetype":
                    continue
                z.write(full, rel, compress_type=zipfile.ZIP_DEFLATED)
    shutil.rmtree(tmp)
    return out_path


def validate(path: str):
    """Structural checks without epubcheck. Returns (ok, [problems])."""
    problems = []
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        if not names or names[0] != "mimetype":
            problems.append("mimetype is not the first entry")
        else:
            if infos[0].compress_type != zipfile.ZIP_STORED:
                problems.append("mimetype is compressed")
            if z.read("mimetype") != b"application/epub+zip":
                problems.append("mimetype content is wrong")
        for required in ("META-INF/container.xml", "OEBPS/content.opf"):
            if required not in names:
                problems.append(f"missing {required}")
        if problems:
            return False, problems

        opf_bytes = z.read("OEBPS/content.opf")
        try:
            opf = ET.fromstring(opf_bytes)
        except ET.ParseError as exc:
            problems.append(f"OEBPS/content.opf: XML error {exc}")
            return False, problems
        ns = {"opf": "http://www.idpf.org/2007/opf"}
        manifest = {}
        for item in opf.findall(".//opf:manifest/opf:item", ns):
            manifest[item.get("id")] = item.get("href")
            if item.get("href") not in names and "OEBPS/" + item.get("href") not in names:
                problems.append(f"manifest href missing from zip: {item.get('href')}")
        for itemref in opf.findall(".//opf:spine/opf:itemref", ns):
            if itemref.get("idref") not in manifest:
                problems.append(f"spine idref not in manifest: {itemref.get('idref')}")
        for name in names:
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                try:
                    ET.fromstring(z.read(name))
                except ET.ParseError as exc:
                    problems.append(f"{name}: XML error {exc}")
    return not problems, problems
