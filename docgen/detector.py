"""Smart variable identification.

Pass 1  Indian identifier patterns (CIN, LLPIN, DIN, PAN, TAN, GSTIN, email, mobile, PIN)
Pass 2  Context rules (names after Mr./Ms. near DIN, company names, addresses, meeting details,
        amounts, dates)
Pass 3  Consistency linking (same value repeated, case variants, amount in words <-> figures,
        same date in different formats)
Pass 4  Optional AI assist (see ai_assist.py) - run separately by the UI.

Every proposal is a Candidate. Nothing is applied until the user accepts it in Template Studio.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import formatters as F

# Variable dictionary: key -> (label, group). Used for suggestions and form labels.
VARIABLES = {
    "entity.name": ("Entity name", "Entity"),
    "entity.short_name": ("Short name", "Entity"),
    "entity.type": ("Entity type", "Entity"),
    "entity.cin": ("CIN", "Entity"),
    "entity.llpin": ("LLPIN", "Entity"),
    "entity.pan": ("Entity PAN", "Entity"),
    "entity.tan": ("TAN", "Entity"),
    "entity.gstin": ("GSTIN", "Entity"),
    "entity.registered_office": ("Registered office", "Entity"),
    "entity.corporate_office": ("Corporate office", "Entity"),
    "entity.email": ("Entity email", "Entity"),
    "entity.phone": ("Entity phone", "Entity"),
    "entity.website": ("Website", "Entity"),
    "entity.incorporation_date": ("Date of incorporation", "Entity"),
    "entity.authorised_capital": ("Authorised capital", "Entity"),
    "entity.paid_up_capital": ("Paid-up capital", "Entity"),
    "entity.roc": ("ROC", "Entity"),
    "entity.ifsca_reg_no": ("IFSCA registration no.", "Entity"),
    "meeting.type": ("Meeting type", "Meeting"),
    "meeting.number": ("Meeting no.", "Meeting"),
    "meeting.date": ("Meeting date", "Meeting"),
    "meeting.time": ("Meeting time", "Meeting"),
    "meeting.venue": ("Venue", "Meeting"),
    "meeting.mode": ("Mode", "Meeting"),
    "meeting.chairperson": ("Chairperson", "Meeting"),
    "signatory.name": ("Signatory name", "Signatory"),
    "signatory.designation": ("Signatory designation", "Signatory"),
    "signatory.din": ("Signatory DIN", "Signatory"),
    "signatory.pan": ("Signatory PAN", "Signatory"),
    "signatory.address": ("Signatory address", "Signatory"),
    "signatory.father_name": ("Signatory father's name", "Signatory"),
    "signatory.gender": ("Signatory gender", "Signatory"),
    "signatory.email": ("Signatory email", "Signatory"),
    "signatory.mobile": ("Signatory mobile", "Signatory"),
    "doc.date": ("Document date", "Document"),
    "doc.place": ("Place", "Document"),
    "doc.ref_no": ("Reference no.", "Document"),
}
for i in range(1, 7):
    for f, lbl in (("name", "name"), ("din", "DIN"), ("designation", "designation"),
                   ("pan", "PAN"), ("address", "address")):
        VARIABLES[f"person{i}.{f}"] = (f"Person {i} {lbl}", f"Person {i}")

PATTERNS = [
    # key, regex, kind
    ("entity.cin", r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b", "CIN"),
    ("entity.gstin", r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", "GSTIN"),
    ("entity.llpin", r"\b[A-Z]{3}-\d{4}\b", "LLPIN"),
    ("entity.tan", r"\b[A-Z]{4}\d{5}[A-Z]\b", "TAN"),
    ("pan", r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b", "PAN"),
    ("din", r"(?i)\b(?:DIN|DPIN|DIN\s*No\.?|DIN\s*Number)\s*[:\-–]?\s*(\d{8})\b", "DIN"),
    ("email", r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b", "Email"),
    ("mobile", r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)", "Mobile"),
    ("entity.ifsca_reg_no", r"\bIFSCA/[A-Z0-9/\-]+\b", "IFSCA reg. no."),
]

DATE_RX = re.compile(
    r"\b(\d{1,2}(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?(?:January|February|March|April|May|June|July|August|"
    r"September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?,?\s+\d{4}"
    r"|(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4})\b", re.I)
TIME_RX = re.compile(r"\b(\d{1,2}[:.]\d{2}\s*(?:a\.?m\.?|p\.?m\.?|AM|PM|hrs|Hrs|hours|IST)(?:\s*\(IST\))?)",
                     re.I)
AMOUNT_RX = re.compile(r"(?:₹|Rs\.?|INR)\s?(\d{1,3}(?:,\d{2})*(?:,\d{3})|\d+)(?:\.\d{1,2})?(?:\s?/-)?")
AMOUNT_WORDS_RX = re.compile(r"\(?\s*(?:Rupees|INR)\s+([A-Za-z ,\-]+?)\s+[Oo]nly\s*\)?")
COMPANY_RX = re.compile(
    r"\b((?:M/s\.?\s+)?[A-Z][A-Za-z0-9&().,'\- ]{2,80}?\s(?:Private Limited|Pvt\.? Ltd\.?|Limited|Ltd\.|LLP|"
    r"PRIVATE LIMITED|LIMITED)(?:\s?\(IFSC Branch\)|\s?– IFSC Branch| - IFSC Branch)?)")
PERSON_RX = re.compile(r"\b(?:Mr\.|Ms\.|Mrs\.|Shri|Smt\.?|Dr\.|CS|CA)\s+([A-Z][a-zA-Z.]*(?:\s+[A-Z][a-zA-Z.]*){0,4})")
ADDRESS_RX = re.compile(
    r"(?:[Rr]egistered [Oo]ffice(?: at| situated at)?|having its registered office at|[Aa]ddress)\s*[:\-]?\s*"
    r"([^\n]{10,250}?[-–\s]\s?[1-9]\d{2}\s?\d{3})")
VENUE_RX = re.compile(r"(?:held at|venue\s*[:\-]|at the registered office of the company at)\s+([^\n]{8,200}?)"
                      r"(?=\s+on\s|\s+at\s+\d|[.;]|$)", re.I)
MEETING_NO_RX = re.compile(r"\b(\d+(?:st|nd|rd|th))\s+(?:\(.*?\)\s+)?(?:\w+\s+){0,2}(?:Board Meeting|Meeting|"
                           r"Annual General Meeting|Extra[- ]?ordinary General Meeting)\b", re.I)


@dataclass
class Candidate:
    text: str                       # exact text in the document
    key: str                        # proposed variable key, e.g. entity.cin
    kind: str                       # what was detected
    source: str = "pattern"         # pattern | context | link | ai | manual
    confidence: float = 0.9
    filter: str = ""                # jinja filter applied when the value is re-inserted
    count: int = 1
    reason: str = ""
    accepted: bool = True
    case_insensitive: bool = False
    linked_to: str = ""             # text of the candidate this one was linked to

    @property
    def expression(self) -> str:
        return f"{{{{ {self.key}{(' | ' + self.filter) if self.filter else ''} }}}}"

    @property
    def label(self) -> str:
        return VARIABLES.get(self.key, (self.key, ""))[0]


@dataclass
class DetectionResult:
    candidates: list[Candidate] = field(default_factory=list)
    text: str = ""

    def add(self, c: Candidate):
        for e in self.candidates:
            if e.text == c.text:
                if c.confidence > e.confidence and e.source != "manual":
                    e.key, e.kind, e.source, e.confidence, e.reason = c.key, c.kind, c.source, c.confidence, c.reason
                return e
        self.candidates.append(c)
        return c


def _count(text: str, s: str) -> int:
    return len(re.findall(re.escape(s), text))


def detect(text: str) -> DetectionResult:
    res = DetectionResult(text=text)
    person_slots: dict[str, int] = {}

    def person_slot(name: str) -> int:
        if name not in person_slots:
            person_slots[name] = len(person_slots) + 1
        return person_slots[name]

    # ---------------- Pass 2a: people (needed first so DIN/PAN attach to the right person)
    for m in PERSON_RX.finditer(text):
        name = m.group(1).strip().rstrip(".,")
        if len(name) < 4 or name.lower() in ("the", "chairman"):
            continue
        slot = person_slot(name)
        res.add(Candidate(name, f"person{slot}.name", "Person name", "context", 0.8,
                          reason="Name after a salutation"))

    # ---------------- Pass 1: identifiers
    for key, rx, kind in PATTERNS:
        for m in re.finditer(rx, text):
            val = m.group(1) if m.groups() else m.group(0)
            k = key
            if key in ("pan", "din", "email", "mobile"):
                # attach to the nearest person mentioned before it, else to the entity
                before = text[max(0, m.start() - 160):m.start()]
                owner = None
                for name, slot in person_slots.items():
                    if name in before:
                        owner = slot
                if key == "din":
                    k = f"person{owner or 1}.din"
                elif key == "pan":
                    is_company_pan = val[3] in "CFTBLJG"
                    k = "entity.pan" if is_company_pan or not owner else f"person{owner}.pan"
                elif key == "email":
                    k = "signatory.email" if owner else "entity.email"
                else:
                    k = "signatory.mobile" if owner else "entity.phone"
            res.add(Candidate(val, k, kind, "pattern", 0.97, reason=f"{kind} format"))

    # ---------------- Pass 2b: companies
    company_counts: dict[str, int] = {}
    for m in COMPANY_RX.finditer(text):
        name = re.sub(r"^(?:M/s\.?\s+)", "", m.group(1)).strip()
        name = re.sub(r"^(?:of|the|for|and|by|with|in|that)\s+", "", name, flags=re.I)
        if len(name.split()) < 2:
            continue
        company_counts[name] = company_counts.get(name, 0) + 1
    if company_counts:
        main = max(company_counts, key=lambda n: (company_counts[n], len(n)))
        res.add(Candidate(main, "entity.name", "Company name", "context", 0.9,
                          reason="Ends with Private Limited / Limited / LLP; most frequent"))
        n = 0
        for other in company_counts:
            if other == main or other.upper() == main.upper() or main in other or other in main:
                continue
            tail = re.search(r"((?:[A-Z][\w&.'\-]*\s+){1,6}(?:Private Limited|Pvt\.? Ltd\.?|Limited|Ltd\.|LLP))$",
                             other)
            if not tail or tail.group(1).upper() == tail.group(1) or main.upper() in other.upper():
                continue
            other = tail.group(1)
            n += 1
            res.add(Candidate(other, f"custom.party_{n}", "Other company", "context", 0.5,
                              reason="Another company named in the text (bank, investor, party)",
                              accepted=False))

    # ---------------- Pass 2c: addresses
    for m in ADDRESS_RX.finditer(text):
        addr = m.group(1).strip().strip(",")
        res.add(Candidate(addr, "entity.registered_office", "Address", "context", 0.85,
                          reason="Follows 'registered office' and ends with a PIN code"))

    # ---------------- Pass 2d: meeting details
    for m in MEETING_NO_RX.finditer(text):
        res.add(Candidate(m.group(1), "meeting.number", "Meeting number", "context", 0.75,
                          reason="Ordinal before 'Board/General Meeting'"))
    for m in TIME_RX.finditer(text):
        res.add(Candidate(m.group(1).strip(), "meeting.time", "Time", "context", 0.8, reason="Time of day"))
    for m in VENUE_RX.finditer(text):
        v = m.group(1).strip().rstrip(",")
        if not DATE_RX.search(v):
            res.add(Candidate(v, "meeting.venue", "Venue", "context", 0.6, reason="Follows 'held at'"))

    # ---------------- dates
    dates: dict[str, list[str]] = {}
    for m in DATE_RX.finditer(text):
        raw = m.group(1)
        d = F.parse_date(raw)
        if not d:
            continue
        dates.setdefault(d.isoformat(), []).append(raw)
    for i, (iso, raws) in enumerate(sorted(dates.items(), key=lambda kv: -len(kv[1]))):
        ctx_key = "meeting.date" if i == 0 else ("doc.date" if i == 1 else f"custom.date_{i - 1}")
        first = raws[0]
        for raw in dict.fromkeys(raws):
            filt = "long_date"
            if re.match(r"\d{1,2}[/\-.]\d{1,2}[/\-.]\d{4}$", raw):
                filt = "short_date"
            elif re.match(r"[A-Za-z]+ \d", raw):
                filt = "us_date"
            if raw.upper() == raw and re.search(r"[A-Z]", raw):
                filt += " | upper"
            src = "pattern" if raw == first else "link"
            res.add(Candidate(raw, ctx_key, "Date", src, 0.85, filter=filt,
                              reason="Date" if src == "pattern" else f"Same date as '{first}'",
                              linked_to="" if raw == first else first))

    # ---------------- amounts (+ linking to amount in words)
    amounts: dict[int, str] = {}
    for m in AMOUNT_RX.finditer(text):
        n = F.to_number(m.group(1))
        if n is None or n < 100:
            continue
        before = text[max(0, m.start() - 120):m.start()].lower()
        if "authori" in before:
            key = "entity.authorised_capital"
        elif "paid" in before or "subscribed" in before:
            key = "entity.paid_up_capital"
        else:
            key = f"custom.amount_{len(amounts) + 1}"
        if int(n) in amounts:
            continue
        amounts[int(n)] = key
        res.add(Candidate(m.group(1), key, "Amount", "context", 0.85, filter="inr",
                          reason="Rupee amount" + (" near 'authorised'" if "authori" in before else "")))
    for m in AMOUNT_WORDS_RX.finditer(text):
        words = m.group(1).strip()
        n = F.words_to_number(words)
        if n is None:
            continue
        full = f"Rupees {words} only" if f"Rupees {words} only" in text else f"Rupees {words} Only"
        if full not in text:
            continue
        key = amounts.get(n)
        if key:
            res.add(Candidate(full, key, "Amount in words", "link", 0.9, filter="inr_words",
                              reason=f"Words equal ₹{F.inr(n)}", linked_to=F.inr(n)))
        else:
            res.add(Candidate(full, f"custom.amount_{len(amounts) + 1}", "Amount in words", "context", 0.7,
                              filter="inr_words", reason=f"Amount in words = ₹{F.inr(n)}"))

    # ---------------- Pass 3: consistency linking (case variants)
    for c in list(res.candidates):
        if c.kind in ("Company name", "Person name"):
            upper = c.text.upper()
            if upper != c.text and upper in text:
                res.add(Candidate(upper, c.key, c.kind, "link", c.confidence, filter="upper",
                                  reason=f"Upper-case form of '{c.text}'", linked_to=c.text))

    # ---------------- counts, and drop candidates fully inside a longer accepted one
    for c in res.candidates:
        c.count = _count(text, c.text)
    longer = sorted(res.candidates, key=lambda c: -len(c.text))
    for c in res.candidates:
        for o in longer:
            if o is c or len(o.text) <= len(c.text):
                continue
            if c.text in o.text and c.count <= _count(text, o.text) and o.kind == "Address":
                c.accepted = False
                c.reason += " (inside address)"
    res.candidates.sort(key=lambda c: (c.key.split(".")[0], c.key))
    return res


def suggest_key(text: str) -> str:
    """Best guess key for a manually selected piece of text."""
    r = detect(text)
    for c in r.candidates:
        if c.text.strip() == text.strip():
            return c.key
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:30] or "value"
    return f"custom.{slug}"
