"""Bengali-aware text normalisation, tokenisation and OCR-confusion helpers.

Everything here is standard library only so the pipeline runs on the system
Python (3.9+) without a virtualenv.
"""
from __future__ import annotations

import re
import unicodedata

ZWNJ = "\u200c"
ZWJ = "\u200d"
DANDA = "\u0964"
DOUBLE_DANDA = "\u0965"

# Bengali block + the two joins. Latin is included so mixed tokens survive.
WORD_RE = re.compile(
    r"[\u0980-\u09FF\u200c\u200d]+"
    r"|[A-Za-z]+(?:['\u2019-][A-Za-z]+)*"
    r"|[0-9\u09e6-\u09ef]+(?:[.,][0-9\u09e6-\u09ef]+)*"
)

PUNCT = "।॥.,;:!?\"'“”‘’()[]{}—–-…*•·/\\|"
_SENT_END = "।?!…\"'”’"
_MATRA_RANGE = "\u09bc\u09be-\u09cd\u09d7\u09e2\u09e3"

# Characters an OCR engine regularly swaps in Bengali print. Mappings are
# treated as symmetric by confusion_map().
# Issue #4: Tesseract read রেসটির as রাসটির (া/ে matra), and the corrector
# instead applied বাসটির via a ব/র initial-letter swap. ব/র is therefore not
# listed here: both are common initials, so swapping them readily produces a
# different real word (বাস/রাস, বাজ/রাজ). The attested া/ে swap is listed.
_CONFUSIONS = {
    "শ": "ষস", "ষ": "শস", "স": "শষ",
    "ন": "ণ", "ণ": "ন",
    "দ": "ড", "ড": "দঢ", "ঢ": "ড",
    "ত": "ৎ", "ৎ": "ত",
    "য": "য়", "য়": "য",
    "ই": "ঈ", "ঈ": "ই", "উ": "ঊ", "ঊ": "উ", "ঋ": "রি",
    "া": "ে", "ে": "াৈ", "ৈ": "ে", "ো": "ৌ", "ৌ": "ো", "ু": "ূ", "ূ": "ু",
    "ং": "ঁঃ", "ঁ": "ং", "ঃ": "ং",
    "চ": "ছ", "ছ": "চ", "জ": "ঝ", "ঝ": "জ",
    "ফ": "বভ", "ভ": "ধফ", "ধ": "ভ",
    "গ": "ম", "ম": "গ",
    "ল": "ন", "ন": "ল",
    "ক": "র", "র": "ক",
    "০": "ও", "ও": "০",
    "৫": "৬", "৬": "৫", "১": "৭", "৭": "১",
    "|": "।", "।": "|",
}

# Characters commonly dropped or inserted by Bengali OCR. Used to propose
# one-character repairs without exploding into the whole alphabet.
COMMON_INSERT = "ািীুূৃেৈোৌ্ংঃঁ়" + "রনতসবলকমদপ"

# Devanagari digits are occasionally produced for Bengali pages.
_DEV_DIGITS = "०१२३४५६७८९"

# NFC deliberately does not compose these (composition exclusions), so OCR
# that emits base + nukta must be unified by hand or dictionary lookup misses.
_NUKTA_PAIRS = (
    ("\u09af\u09bc", "\u09df"),  # য + ় -> য়
    ("\u09a1\u09bc", "\u09dc"),  # ড + ় -> ড়
    ("\u09a2\u09bc", "\u09dd"),  # ঢ + ় -> ঢ়
)


def compose_nukta(text: str) -> str:
    for decomposed, composed in _NUKTA_PAIRS:
        if decomposed in text:
            text = text.replace(decomposed, composed)
    return text


def normalize(text: str) -> str:
    """Canonicalise a whole document, preserving line breaks."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFC", text)
    text = compose_nukta(text)
    text = text.replace("\u00a0", " ").replace("\u2007", " ").replace("\u202f", " ")
    text = text.replace("\u00ad", "")          # soft hyphen
    text = text.replace(ZWJ, "")               # ZWJ is noise in print text
    text = text.replace("\u09f7", DANDA)       # Bengali abbreviation sign
    text = text.replace("\ufeff", "")
    for i, d in enumerate(_DEV_DIGITS):
        if d in text:
            text = text.replace(d, "০১২৩৪৫৬৭৮৯"[i])
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" +([,.;:!?।॥])", r"\1", text)
    text = re.sub(r"\n[ ]+", "\n", text)
    text = re.sub(r"[ ]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n")


def normalize_line(line: str) -> str:
    return re.sub(r"\s+", " ", normalize(line).replace("\n", " ")).strip()


def is_bengali(ch: str) -> bool:
    return "\u0980" <= ch <= "\u09ff"


def has_bengali(text: str) -> bool:
    return any(is_bengali(c) for c in text)


def has_bengali_letter(text: str) -> bool:
    """True when text contains an actual Bengali letter (not just digits)."""
    for c in text:
        o = ord(c)
        if 0x0985 <= o <= 0x09B9 or o in (0x09DC, 0x09DD, 0x09DF, 0x09F0, 0x09F1):
            return True
    return False


def word_tokens(text: str):
    """Yield (token, start, end) for dictionary-relevant tokens."""
    for m in WORD_RE.finditer(text):
        yield m.group(0), m.start(), m.end()


def strip_punct(token: str):
    """Split leading/trailing punctuation off a token. Returns (core, pre, post)."""
    i, j = 0, len(token)
    while i < j and token[i] in PUNCT:
        i += 1
    while j > i and token[j - 1] in PUNCT:
        j -= 1
    return token[i:j], token[:i], token[j:]


def dictionary_key(token: str) -> str:
    """Key used for dictionary membership tests."""
    core, _, _ = strip_punct(token)
    core = unicodedata.normalize("NFC", core).replace(ZWJ, "").replace(ZWNJ, "")
    core = compose_nukta(core)
    if not has_bengali(core) and not core.isalpha():
        return ""
    return core.lower() if core.isascii() else core


def skeleton(text: str) -> str:
    """Consonant skeleton: drop matras/nukta/virama for fuzzy comparison."""
    return re.sub("[" + _MATRA_RANGE + "]", "", text)


def ends_sentence(line: str) -> bool:
    line = line.rstrip()
    return bool(line) and line[-1] in _SENT_END


_NO_SPACE_BEFORE = set("।॥,.;:!?)]}”’…")


def smart_quotes(text: str) -> str:
    """Convert straight quotes to curly ones, alternating per paragraph."""
    if "'" not in text and '"' not in text:
        return text
    out = []
    single_open = True
    double_open = True
    for ch in text:
        if ch == "'":
            out.append("\u2018" if single_open else "\u2019")
            single_open = not single_open
        elif ch == '"':
            out.append("\u201c" if double_open else "\u201d")
            double_open = not double_open
        else:
            out.append(ch)
    s = "".join(out)
    s = re.sub(r"\s+([।॥,.;:!?)\]”’…])", r"\1", s)
    s = re.sub(r"([“‘(\[])\s+", r"\1", s)
    return s


def clean_paragraph(text: str, quotes: bool = True) -> str:
    text = normalize_line(text)
    text = re.sub(r"\.{3,}", "…", text)
    text = re.sub(r"\s*([।॥])\s*\1+", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text)
    if quotes:
        text = smart_quotes(text)
    return text.strip()


def confusion_map():
    """Symmetric character-confusion map."""
    out = {}
    for a, bs in _CONFUSIONS.items():
        for b in bs:
            out.setdefault(a, set()).add(b)
            out.setdefault(b, set()).add(a)
    out.pop("।", None)
    out.pop("|", None)
    return out


def bounded_edit_distance(a: str, b: str, limit: int = 2) -> int:
    """Levenshtein distance, returning limit+1 as soon as it is exceeded."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if cur[j] < best:
                best = cur[j]
        if best > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def page_number_like(line: str) -> bool:
    """True for bare page numbers, including Bengali digits and dashes."""
    s = line.strip().strip("-–—[]() ")
    if not s or len(s) > 6:
        return False
    if re.fullmatch(r"[0-9০-৯]+", s):
        return True
    return bool(re.fullmatch(r"[ivxlcdmIVXLCDM]+", s))


def digit_signature(line: str) -> str:
    """Replace digits with # so running heads with changing numbers match."""
    return re.sub(r"[0-9০-৯]+", "#", line)
