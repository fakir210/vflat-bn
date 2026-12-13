"""Bengali digit handling and number words.

The number-word rules follow the Bangladeshi lakh/crore system used by
saizul/bangla-number-words (MIT). Only the pieces useful for book text are
implemented here, in Python and without a Node runtime.
"""
from __future__ import annotations

import re

BN_DIGITS = "০১২৩৪৫৬৭৮৯"
EN_DIGITS = "0123456789"
_BN_TO_EN = str.maketrans(BN_DIGITS, EN_DIGITS)

_ONES = ["শূন্য", "এক", "দুই", "তিন", "চার", "পাঁচ", "ছয়", "সাত", "আট", "নয়",
         "দশ", "এগারো", "বারো", "তেরো", "চৌদ্দ", "পনেরো", "ষোল", "সতেরো", "আঠারো", "উনিশ"]
_TWENTIES = [
    "বিশ", "একুশ", "বাইশ", "তেইশ", "চব্বিশ", "পঁচিশ", "ছাব্বিশ", "সাতাশ", "আঠাশ", "ঊনত্রিশ",
    "ত্রিশ", "একত্রিশ", "বত্রিশ", "তেত্রিশ", "চৌত্রিশ", "পঁয়ত্রিশ", "ছত্রিশ", "সাঁইত্রিশ", "আটত্রিশ", "ঊনচল্লিশ",
    "চল্লিশ", "একচল্লিশ", "বিয়াল্লিশ", "তেতাল্লিশ", "চুয়াল্লিশ", "পঁয়তাল্লিশ", "ছেচল্লিশ", "সাতচল্লিশ", "আটচল্লিশ", "ঊনপঞ্চাশ",
    "পঞ্চাশ", "একান্ন", "বায়ান্ন", "তিপ্পান্ন", "চুয়ান্ন", "পঞ্চান্ন", "ছাপ্পান্ন", "সাতান্ন", "আটান্ন", "ঊনষাট",
    "ষাট", "একষট্টি", "বাষট্টি", "তেষট্টি", "চৌষট্টি", "পঁয়ষট্টি", "ছেষট্টি", "সাতষট্টি", "আটষট্টি", "ঊনসত্তর",
    "সত্তর", "একাত্তর", "বাহাত্তর", "তিয়াত্তর", "চুয়াত্তর", "পঁচাত্তর", "ছিয়াত্তর", "সাতাত্তর", "আটাত্তর", "ঊনআশি",
    "আশি", "একাশি", "বিরাশি", "তিরাশি", "চুরাশি", "পঁচাশি", "ছিয়াশি", "সাতাশি", "আটাশি", "ঊননব্বই",
    "নব্বই", "একানব্বই", "বিরানব্বই", "তিরানব্বই", "চুরানব্বই", "পঁচানব্বই", "ছিয়ানব্বই", "সাতানব্বই", "আটানব্বই", "নিরানব্বই",
]
_TENS = {2: "বিশ", 3: "ত্রিশ", 4: "চল্লিশ", 5: "পঞ্চাশ", 6: "ষাট", 7: "সত্তর",
         8: "আশি", 9: "নব্বই"}
_NUM_RE = re.compile(r"(?<![\w.])[0-9০-৯][0-9০-৯.,:/-]*(?![\w])")
_URL_RE = re.compile(r"https?://\S+|www\.\S+|\S+@\S+")
_ROMAN = re.compile(r"^[ivxlcdm]+$", re.IGNORECASE)


def to_bengali_digits(text: str) -> str:
    return text.translate(str.maketrans(EN_DIGITS, BN_DIGITS))


def to_latin_digits(text: str) -> str:
    return text.translate(_BN_TO_EN)


def mixed_digit_scripts(text: str):
    """Yield tokens that contain both Bengali and Latin digits."""
    for token in re.findall(r"[\w\u0980-\u09ff.,:/-]*[0-9০-৯][\w\u0980-\u09ff.,:/-]*", text):
        if any(c in EN_DIGITS for c in token) and any(c in BN_DIGITS for c in token):
            yield token


def _two(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if 20 <= n <= 99:
        return _TWENTIES[n - 20]
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS[tens]
    return _TENS[tens] + " " + _ONES[ones]


def bangla_words(value) -> str:
    """125000 -> 'এক লক্ষ পঁচিশ হাজার'."""
    neg = False
    text = str(value).strip()
    if text.startswith("-"):
        neg, text = True, text[1:]
    if "." in text:
        whole, frac = text.split(".", 1)
    else:
        whole, frac = text, ""
    try:
        n = int(whole) if whole else 0
    except ValueError:
        raise ValueError(f"not a number: {value}")
    parts = []
    crore, rem = divmod(n, 10_000_000)
    lakh, rem = divmod(rem, 100_000)
    thousand, rem = divmod(rem, 1000)
    hundred, rem = divmod(rem, 100)
    if crore:
        parts.append(_two(crore) + " কোটি")
    if lakh:
        parts.append(_two(lakh) + " লক্ষ")
    if thousand:
        parts.append(_two(thousand) + " হাজার")
    if hundred:
        parts.append(_ONES[hundred] + "শত")
    if rem:
        parts.append(_two(rem))
    words = " ".join(parts) if parts else _ONES[0]
    if frac:
        words += " দশমিক " + " ".join(_ONES[int(d)] if d.isdigit() else d for d in frac)
    return ("ঋণাত্মক " if neg else "") + words


def normalize_digits(text: str, mode: str = "keep") -> str:
    """Make digit scripts consistent without touching URLs/emails.

    mode: keep | bengali | latin
    """
    if mode not in ("keep", "bengali", "latin") or mode == "keep":
        return text
    protected = [m.span() for m in _URL_RE.finditer(text)]
    out = []
    last = 0
    for m in _NUM_RE.finditer(text):
        start, end = m.span()
        if any(a <= start < b for a, b in protected):
            continue
        token = m.group(0)
        # leave things that look like identifiers (B4, ISBN-13 already handled)
        before = text[start - 1] if start > 0 else ""
        after = text[end] if end < len(text) else ""
        if before.isascii() and before.isalpha():
            continue
        if after.isascii() and after.isalpha():
            continue
        new = to_bengali_digits(token) if mode == "bengali" else to_latin_digits(token)
        out.append(text[last:start])
        out.append(new)
        last = end
    out.append(text[last:])
    return "".join(out)
