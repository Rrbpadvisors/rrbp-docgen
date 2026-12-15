"""Indian formatting helpers, exposed to templates as Jinja filters.

Examples inside a Word template:
    {{ entity.name | upper }}
    {{ meeting.date | long_date }}          -> 12th October, 2026
    {{ entity.authorised_capital | inr }}   -> 10,00,000
    {{ entity.authorised_capital | inr_words }} -> Rupees Ten Lakh only
    {{ meeting.date | fy }}                 -> 2026-27
    {{ signatory.gender | he_she }}         -> he / she
"""
from __future__ import annotations

import re
from datetime import date, datetime

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
         "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
         "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

DATE_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y",
                "%d %B %Y", "%d %B, %Y", "%B %d, %Y", "%d %b %Y", "%d %b, %Y"]


# ---------------------------------------------------------------- dates
def parse_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    s = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    s = re.sub(r"\s+", " ", s.replace(" of ", " "))
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def ordinal(n) -> str:
    n = int(n)
    if 10 <= n % 100 <= 20:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def long_date(value) -> str:
    """12th October, 2026"""
    d = parse_date(value)
    if not d:
        return str(value or "")
    return f"{ordinal(d.day)} {MONTHS[d.month - 1]}, {d.year}"


def short_date(value) -> str:
    """12/10/2026"""
    d = parse_date(value)
    return d.strftime("%d/%m/%Y") if d else str(value or "")


def us_date(value) -> str:
    """October 12, 2026"""
    d = parse_date(value)
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}" if d else str(value or "")


def iso_date(value) -> str:
    d = parse_date(value)
    return d.isoformat() if d else str(value or "")


def weekday(value) -> str:
    d = parse_date(value)
    return d.strftime("%A") if d else ""


def fy(value) -> str:
    """Indian financial year label for a date: 2026-27."""
    d = parse_date(value) or date.today()
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


# -------------------------------------------------------------- amounts
def to_number(value) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = re.sub(r"(?i)(rs\.?|inr|₹|/-|\s)", "", str(value)).replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def inr(value, decimals: int = 0) -> str:
    """Indian digit grouping: 1234567 -> 12,34,567"""
    n = to_number(value)
    if n is None:
        return str(value or "")
    neg = n < 0
    n = abs(n)
    whole = int(n)
    frac = f"{n - whole:.{decimals}f}"[1:] if decimals else ""
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
        s = f"{head},{tail}"
    return ("-" if neg else "") + s + frac


def rupees(value) -> str:
    """₹10,00,000"""
    n = to_number(value)
    return f"₹{inr(n)}" if n is not None else str(value or "")


def _two(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")).strip()


def _three(n: int) -> str:
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append(_ONES[h] + " Hundred")
    if r:
        parts.append(_two(r))
    return " ".join(parts)


def number_words(n: int) -> str:
    """Indian system words: 1500000 -> Fifteen Lakh"""
    n = int(n)
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(number_words(crore) + " Crore")
    if lakh:
        parts.append(_two(lakh) + " Lakh")
    if thousand:
        parts.append(_two(thousand) + " Thousand")
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def inr_words(value) -> str:
    """Rupees Ten Lakh only  (paise included when present)."""
    n = to_number(value)
    if n is None:
        return str(value or "")
    whole = int(n)
    paise = int(round((n - whole) * 100))
    s = f"Rupees {number_words(whole)}"
    if paise:
        s += f" and {_two(paise)} Paise"
    return s + " only"


def words(value) -> str:
    n = to_number(value)
    return number_words(int(n)) if n is not None else str(value or "")


_WORD_VALUES = {w.lower(): i for i, w in enumerate(_ONES) if w}
_WORD_VALUES.update({w.lower(): i * 10 for i, w in enumerate(_TENS) if w})
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100_000, "lakhs": 100_000,
           "lac": 100_000, "lacs": 100_000, "crore": 10_000_000, "crores": 10_000_000}


def words_to_number(text: str) -> int | None:
    """'Rupees Ten Lakh only' -> 1000000. Returns None if not parseable."""
    tokens = re.findall(r"[a-zA-Z]+", text.lower())
    tokens = [t for t in tokens if t not in ("rupees", "rupee", "only", "and", "inr", "rs")]
    if not tokens:
        return None
    total, current = 0, 0
    for t in tokens:
        if t in _WORD_VALUES:
            current += _WORD_VALUES[t]
        elif t == "hundred":
            current = (current or 1) * 100
        elif t in _SCALES:
            total += (current or 1) * _SCALES[t]
            current = 0
        else:
            return None
    return total + current


# ------------------------------------------------------------- grammar
def _g(value) -> str:
    return str(value or "").strip().lower()


def he_she(gender) -> str:
    return "she" if _g(gender) in ("f", "female", "woman", "ms", "mrs") else "he"


def his_her(gender) -> str:
    return "her" if _g(gender) in ("f", "female", "woman", "ms", "mrs") else "his"


def him_her(gender) -> str:
    return "her" if _g(gender) in ("f", "female", "woman", "ms", "mrs") else "him"


def salutation(gender) -> str:
    return "Ms." if _g(gender) in ("f", "female", "woman", "ms", "mrs") else "Mr."


def son_daughter(gender) -> str:
    return "daughter" if _g(gender) in ("f", "female", "woman", "ms", "mrs") else "son"


def plural(items,singular: str = "", plural_form: str = "") -> str:
    n = len(items) if hasattr(items, "__len__") and not isinstance(items, str) else int(items or 0)
    return singular if n == 1 else (plural_form or singular + "s")


def join_and(items, attr: str | None = None) -> str:
    """['A','B','C'] -> 'A, B and C'"""
    vals = [str(i.get(attr) if attr and isinstance(i, dict) else i) for i in (items or [])]
    vals = [v for v in vals if v]
    if len(vals) <= 1:
        return "".join(vals)
    return ", ".join(vals[:-1]) + " and " + vals[-1]


def title_case(value) -> str:
    keep = {"pvt.", "ltd.", "llp", "ifsc", "gift", "sez", "pvt", "ltd", "opc", "huf"}
    out = []
    for w in str(value or "").split():
        lw = w.lower()
        if lw in keep:
            out.append(w.upper() if lw in ("llp", "ifsc", "gift", "sez", "opc", "huf") else w.capitalize())
        else:
            out.append(w.capitalize())
    return " ".join(out)


FILTERS = {
    "long_date": long_date, "short_date": short_date, "us_date": us_date, "iso": iso_date,
    "weekday": weekday, "fy": fy, "ordinal": ordinal,
    "inr": inr, "rupees": rupees, "inr_words": inr_words, "words": words,
    "he_she": he_she, "his_her": his_her, "him_her": him_her, "salutation": salutation, "son_daughter": son_daughter,
    "plural": plural, "join_and": join_and, "title_case": title_case,
}

# Shown in the Template Studio help panel.
FILTER_HELP = [
    ("upper", "ABC PRIVATE LIMITED"),
    ("title_case", "Abc Private Limited"),
    ("long_date", "12th October, 2026"),
    ("short_date", "12/10/2026"),
    ("us_date", "October 12, 2026"),
    ("weekday", "Monday"),
    ("fy", "2026-27"),
    ("inr", "10,00,000"),
    ("rupees", "₹10,00,000"),
    ("inr_words", "Rupees Ten Lakh only"),
    ("he_she / his_her / salutation", "he / his / Mr."),
    ("join_and('name')", "A, B and C"),
]
