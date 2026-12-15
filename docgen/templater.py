"""Template creation (sample -> template) and rendering (template + data -> document).

Template language (Jinja2 inside Word, via docxtpl):
    {{ entity.name }}                       value
    {{ meeting.date | long_date }}          value with formatter
    {%p for d in directors %} ... {{ d.name }} ... {%p endfor %}   repeat a paragraph block
    {%tr for d in directors %} ... {%tr endfor %}                    repeat a table row
    {%p if entity.type == 'LLP' %} ... {%p endif %}                  conditional block
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import jinja2
from docx import Document
from docxtpl import DocxTemplate

from . import formatters as F
from .detector import VARIABLES, Candidate
from .docxutil import doc_text, replace_everywhere

BLANK = "________________"


# ------------------------------------------------------------------ jinja
class BlankUndefined(jinja2.Undefined):
    """Missing values print as a blank line instead of crashing the render."""
    __slots__ = ()

    def __str__(self):
        return BLANK

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return BlankUndefined(name=f"{self._undefined_name}.{name}")

    def __iter__(self):
        return iter(())

    def __bool__(self):
        return False

    def __len__(self):
        return 0


def jinja_env() -> jinja2.Environment:
    env = jinja2.Environment(undefined=BlankUndefined, autoescape=False,
                             finalize=lambda v: BLANK if v is None or (isinstance(v, str) and v == "") else v)
    env.filters.update(F.FILTERS)
    return env


# ------------------------------------------------------------------ sample -> template
def make_template(sample_docx: Path, candidates: list[Candidate], out_path: Path) -> dict:
    """Replace each accepted candidate's text with its {{ expression }}. Returns counts per key."""
    doc = Document(str(sample_docx))
    counts: dict[str, int] = {}
    accepted = [c for c in candidates if c.accepted and c.text.strip()]
    # longest first so 'ABC Private Limited' is replaced before 'ABC'
    for c in sorted(accepted, key=lambda c: -len(c.text)):
        n = replace_everywhere(doc, c.text, c.expression, c.case_insensitive)
        counts[c.key] = counts.get(c.key, 0) + n
    doc.save(str(out_path))
    return counts


# ------------------------------------------------------------------ variable discovery
@dataclass
class TemplateVar:
    key: str            # entity.name, directors[].name, custom.purpose
    filters: list[str]
    in_loop: str = ""   # name of list when inside a loop

    @property
    def group(self) -> str:
        root = self.key.split(".")[0].split("[")[0]
        if root in ("entity", "meeting", "signatory", "doc"):
            return root.capitalize()
        if root.startswith("person"):
            return "People"
        if self.key.endswith("[]") or "[]" in self.key:
            return "Lists"
        return "Other details"

    @property
    def label(self) -> str:
        if self.key in VARIABLES:
            return VARIABLES[self.key][0]
        tail = self.key.split(".")[-1].replace("[]", "")
        return tail.replace("_", " ").capitalize()


_EXPR = re.compile(r"\{\{-?\s*(.+?)\s*-?\}\}", re.S)
_TAG = re.compile(r"\{%-?\s*(?:p|tr|tc|r)?\s*(for|if|elif)\s+(.+?)\s*-?%\}", re.S)
_IDENT = re.compile(r"\b([a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)+|[a-zA-Z_]\w*)\b")
_KEYWORDS = {"and", "or", "not", "in", "is", "if", "else", "true", "false", "none", "True", "False",
             "None", "loop", "for", "endfor", "endif", "defined"}


def template_text(path: Path) -> str:
    tpl = DocxTemplate(str(path))
    tpl.init_docx()
    xml = tpl.patch_xml(tpl.get_xml())
    parts = [xml]
    try:
        for _, part in tpl.get_headers_footers(tpl.HEADER_URI):
            parts.append(tpl.patch_xml(tpl.get_part_xml(part)))
        for _, part in tpl.get_headers_footers(tpl.FOOTER_URI):
            parts.append(tpl.patch_xml(tpl.get_part_xml(part)))
    except Exception:
        pass
    text = " ".join(re.sub(r"<[^>]+>", " ", x) for x in parts)
    return html.unescape(re.sub(r"\s+", " ", text))


def plain_text(path: Path) -> str:
    try:
        return doc_text(Document(str(path)))
    except Exception:
        return ""


def find_variables(path: Path) -> list[TemplateVar]:
    text = template_text(path)
    loops: dict[str, str] = {}
    found: dict[str, TemplateVar] = {}

    def add(ident: str, filters: list[str]):
        root, *rest = ident.split(".")
        if root in _KEYWORDS or root.isdigit():
            return
        if root in loops:
            key = f"{loops[root]}[]" + ("." + ".".join(rest) if rest else "")
            var = TemplateVar(key, filters, loops[root])
        else:
            var = TemplateVar(ident, filters)
        if var.key not in found:
            found[var.key] = var

    # walk tags and expressions in document order
    tokens = sorted([(m.start(), "tag", m) for m in _TAG.finditer(text)] +
                    [(m.start(), "expr", m) for m in _EXPR.finditer(text)], key=lambda t: t[0])
    for _, kind, m in tokens:
        if kind == "tag":
            word, rest = m.group(1), m.group(2)
            if word == "for":
                lm = re.match(r"(\w+)(?:\s*,\s*\w+)?\s+in\s+([\w.]+)", rest)
                if lm:
                    loops[lm.group(1)] = lm.group(2)
                    found.setdefault(lm.group(2), TemplateVar(lm.group(2) + "[]", [], lm.group(2)))
                continue
            for ident in _IDENT.findall(re.sub(r"(['\"]).*?\1", "", rest)):
                add(ident, [])
        else:
            expr = m.group(1)
            head, *filts = [s.strip() for s in expr.split("|")]
            head = re.sub(r"(['\"]).*?\1", "", head)
            ids = _IDENT.findall(head)
            if ids:
                add(ids[0], [f.split("(")[0] for f in filts])
    # drop list placeholders that only exist as loop markers when fields are known
    return list(found.values())


# ------------------------------------------------------------------ context
def _person_dict(p: dict | None) -> dict:
    if not p:
        return {}
    d = {k: (p.get(k) or "") for k in ("name", "father_name", "din", "pan", "dob", "gender", "nationality",
                                      "occupation", "address", "email", "mobile", "designation", "role",
                                      "appointment_date", "shareholding")}
    d["designation"] = d["designation"] or d["role"]
    return d


def build_context(db, entity_id=None, meeting_id=None, signatory_link_id=None,
                  overrides: dict | None = None, director_ids: list[int] | None = None) -> dict:
    """Assemble the data a template sees. `overrides` are flat {key: value} from the form."""
    from .db import DIRECTOR_ROLES
    ctx: dict = {"entity": {}, "meeting": {}, "signatory": {}, "doc": {}, "custom": {},
                 "directors": [], "people": [], "kmp": [], "partners": []}
    ctx["doc"]["date"] = date.today().isoformat()
    ctx["doc"]["place"] = db.get_setting("default_place", "Ahmedabad") if db else "Ahmedabad"
    ctx["firm"] = {"name": "RRBP Advisors", "website": "www.rrbp.in", "email": "cs@rrbp.in"}
    if db and entity_id:
        e = db.entity(entity_id) or {}
        ctx["entity"] = {k: (v if v is not None else "") for k, v in e.items()}
        people = [_person_dict(p) | {"link_id": p["link_id"]} for p in db.entity_people(entity_id)]
        ctx["people"] = people
        dirs = [p for p in people if p["role"] in DIRECTOR_ROLES or p["role"] == "Designated Partner"]
        if director_ids is not None:
            dirs = [p for p in dirs if p["link_id"] in director_ids]
        ctx["directors"] = dirs
        ctx["partners"] = [p for p in people if "Partner" in (p["role"] or "")]
        ctx["kmp"] = [p for p in people if p["role"] in ("Company Secretary", "CFO", "CEO",
                                                          "Managing Director", "Whole-time Director")]
        for i, p in enumerate(dirs, 1):
            ctx[f"person{i}"] = p
        if signatory_link_id:
            sig = next((p for p in people if p["link_id"] == signatory_link_id), None)
            ctx["signatory"] = sig or {}
        elif dirs:
            ctx["signatory"] = dirs[0]
    if db and meeting_id:
        m = db.one("SELECT * FROM meetings WHERE id=?", (meeting_id,)) or {}
        ctx["meeting"] = {k: (v if v is not None else "") for k, v in m.items()}
    for key, value in (overrides or {}).items():
        set_path(ctx, key, value)
    return ctx


def set_path(ctx: dict, key: str, value):
    if "[]" in key:
        return  # list fields come from master data
    parts = key.split(".")
    cur = ctx
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[p] = nxt
        cur = nxt
    cur[parts[-1]] = value


def get_path(ctx: dict, key: str):
    cur = ctx
    for p in key.split("."):
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return ""
    return cur if not isinstance(cur, (dict, list)) else ""


# ------------------------------------------------------------------ render
def render(template_path: Path, context: dict, out_path: Path) -> Path:
    tpl = DocxTemplate(str(template_path))
    tpl.render(context, jinja_env(), autoescape=True)
    tpl.save(str(out_path))
    return out_path


def render_string(pattern: str, context: dict) -> str:
    try:
        return jinja_env().from_string(pattern).render(**context)
    except Exception:
        return pattern


def check_template(path: Path) -> list[str]:
    """Return a list of problems (unbalanced tags, bad syntax) - empty when OK."""
    problems = []
    text = template_text(path)
    for m in re.finditer(r"\{\{(?![^}]*\}\})", text):
        problems.append(f"Unclosed '{{{{' near: {text[m.start():m.start() + 40]}")
    try:
        jinja_env().parse(re.sub(r"\{%-?\s*(p|tr|tc|r)\s", "{% ", text))
    except jinja2.TemplateSyntaxError as e:
        problems.append(f"Template syntax: {e.message}")
    return problems
