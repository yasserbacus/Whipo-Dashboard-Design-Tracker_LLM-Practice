"""Small shared helpers: text normalisation, similarity, colours, dates, ids."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
from difflib import SequenceMatcher

# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------
_SPACES = str.maketrans({" ": " ", " ": " ", " ": " "})
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "..."})
STOP_WORDS = {"and", "the", "of", "a", "an", "for", "to", "with", "amp", "on", "in", "by", "or"}
PLATFORM_WORDS = {"app", "web", "mobile", "desktop", "mweb", "ios", "android"}


def clean(s: str | None) -> str:
    """Unescape HTML entities and normalise whitespace; keeps case, dashes and quotes (for display)."""
    if not s:
        return ""
    s = html.unescape(s).translate(_SPACES)
    return re.sub(r"\s+", " ", s).strip()


def flat(s: str | None) -> str:
    """clean() plus typographic quotes/dashes flattened to ASCII (for comparing)."""
    return clean(s).translate(_QUOTES)


def norm_text(s: str) -> str:
    """Comparison key for copy: case-folded, digits collapsed, trailing punctuation dropped."""
    s = flat(s).casefold()
    s = re.sub(r"\d[\d,.]*", "#", s)
    return s.rstrip(" .:!")


def words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", clean(s).lower())


def stem(w: str) -> str:
    if len(w) > 3 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def tokens(s: str, drop_platform: bool = True) -> set[str]:
    out = set()
    for w in words(s):
        if w in STOP_WORDS or (drop_platform and w in PLATFORM_WORDS):
            continue
        out.add(stem(w))
    return out


def seq_ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def name_similarity(a: str, b: str) -> float:
    """Similarity of two short names (section/frame titles), 0..1."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    jac = inter / len(ta | tb)
    cont = (inter / min(len(ta), len(tb))) * 0.85 if inter else 0.0
    seq = 0.9 * seq_ratio(" ".join(sorted(ta)), " ".join(sorted(tb)))
    seq2 = 0.9 * seq_ratio(" ".join(w for w in words(a) if w not in PLATFORM_WORDS),
                           " ".join(w for w in words(b) if w not in PLATFORM_WORDS))
    return max(jac, cont, seq, seq2)


def split_parens(s: str) -> tuple[str, str]:
    """'Request payout (e-wallet, filled)' -> ('Request payout', 'e-wallet, filled')."""
    inner = " ".join(re.findall(r"\(([^)]*)\)", s))
    outer = re.sub(r"\([^)]*\)", " ", s)
    return clean(outer), clean(inner)


def levenshtein(a: str, b: str, limit: int = 3) -> int:
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def classify_copy_diff(a: str, b: str) -> str:
    """What kind of difference is between two similar strings."""
    ca, cb = clean(a), clean(b)
    if ca == cb:
        return "same"
    if ca.casefold() == cb.casefold():
        return "case"
    strip = lambda s: re.sub(r"[^\w\s]", "", s).casefold().split()
    wa, wb = strip(ca), strip(cb)
    if wa == wb:
        return "punctuation"
    if [stem(w) for w in wa] == [stem(w) for w in wb]:
        return "plural"
    if len(wa) == len(wb):
        diffs = [(x, y) for x, y in zip(wa, wb) if x != y]
        if len(diffs) == 1 and levenshtein(*diffs[0], limit=2) <= 2 and min(len(diffs[0][0]), len(diffs[0][1])) > 3:
            return "typo"
    return "wording"


def is_sentence_case(s: str, proper: set[str], phrases: list[str]) -> bool:
    """True if only the first word of each clause (and proper nouns / acronyms) is capitalised."""
    t = clean(s)
    for p in phrases:
        t = t.replace(p, " ")
    for clause in re.split(r"[:·•|?!]|\s[–—-]\s|\.\s", t):
        ws = re.findall(r"[A-Za-z][A-Za-z'\-]*", clause)
        for w in ws[1:]:
            if not w[0].isupper() or w.isupper() or w in proper:
                continue
            if w.endswith("s") and (w[:-1].isupper() or w[:-1] in proper):   # FAQs, IDs
                continue
            return False
    return True


_ANTONYMS = [("create", "delete"), ("add", "remove"), ("show", "hide"), ("enable", "disable"), ("accept", "decline"),
             ("accept", "reject"), ("open", "close"), ("on", "off"), ("yes", "no"), ("start", "end"), ("before", "after"),
             ("min", "max"), ("minimum", "maximum"), ("upper", "lower"), ("uppercase", "lowercase"), ("save", "discard"), ("follow", "unfollow"), ("in", "out"),
             ("first", "last"), ("next", "previous"), ("pay", "refund"), ("approve", "reject"), ("approved", "rejected")]
_ANT = {frozenset(p) for p in _ANTONYMS}


def opposite_meaning(a: str, b: str) -> bool:
    """True when two similar strings differ by an opposite word (Create/Delete, complete/incomplete)."""
    wa, wb = {stem(w) for w in words(a)}, {stem(w) for w in words(b)}
    da, db = wa - wb, wb - wa
    for x in da:
        for y in db:
            if frozenset((x, y)) in _ANT:
                return True
            for p, q in ((x, y), (y, x)):
                for pre in ("in", "un", "dis", "non"):
                    rest = p[len(pre):]
                    if p.startswith(pre) and len(rest) >= 4 and (q == rest or q.startswith(rest) or rest.startswith(q)):
                        return True
    return False


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------
def rgba_to_hex(c: dict | None, opacity: float = 1.0) -> str | None:
    if not c:
        return None
    r, g, b = (max(0, min(255, round(c.get(k, 0) * 255))) for k in ("r", "g", "b"))
    return f"#{r:02X}{g:02X}{b:02X}"


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def color_distance(a: str | None, b: str | None) -> float:
    if not a or not b:
        return 0.0
    (r1, g1, b1), (r2, g2, b2) = hex_to_rgb(a), hex_to_rgb(b)
    return ((r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2) ** 0.5


def _lum(h: str) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


# ---------------------------------------------------------------------------
# Dates mentioned in names/notes, e.g. "(Nov 25)", "Dec 7", "client text, Nov 29"
# ---------------------------------------------------------------------------
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DATE_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b(?:,?\s*(20\d\d))?", re.I)


def dates_in(text: str, today: dt.date | None = None) -> list[str]:
    today = today or dt.date.today()
    out = []
    for m in _DATE_RE.finditer(text or ""):
        mon = _MONTHS[m.group(1).lower()[:3]]
        day = int(m.group(2))
        year = int(m.group(3)) if m.group(3) else today.year
        try:
            d = dt.date(year, mon, day)
        except ValueError:
            continue
        if not m.group(3) and d > today + dt.timedelta(days=31):
            d = d.replace(year=year - 1)
        out.append(d.isoformat())
    return out


# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------
def stable_id(*parts) -> str:
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def parse_iso(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def figma_link(file_key: str, node_id: str | None) -> str:
    base = f"https://www.figma.com/design/{file_key}"
    return f"{base}?node-id={node_id.replace(':', '-')}" if node_id else base


def compile_all(patterns) -> list[re.Pattern]:
    return [re.compile(p) for p in (patterns or [])]


def any_match(pats: list[re.Pattern], s: str) -> bool:
    return any(p.search(s) for p in pats)
