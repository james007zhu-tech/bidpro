#!/usr/bin/env python3
"""bidpro preflight check.

Automated zero-defect QA for B2B tender packages. Reads a bid manifest (YAML or
JSON) and checks the bid HTML/PDF, USB delivery folder and envelope text against
the 12 preflight gates plus pipeline gates (Day-0 alignment, domain sign-offs,
finance lock & cost anchoring).

Stdlib only. Optional external tools, used when installed:
  pdftotext / pdfinfo  - PDF text and page boxes
  pdfimages            - extract embedded PDF images for metadata/OCR scans
  pdftoppm             - rasterize PDF pages for OCR
  tesseract            - OCR of embedded images and scanned pages

Exit codes: 0 = no hard failure, 1 = hard failure (or warning with --strict),
2 = usage or manifest error.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
from html.parser import HTMLParser
from pathlib import Path

VERSION = "1.2.0"

PASS, FAIL, WARN, MANUAL, SKIP = "PASS", "FAIL", "WARN", "MANUAL", "SKIP"

GATES = [
    ("M0", "Day-0 kickoff alignment sign-off"),
    ("S", "Domain sign-offs before executive review"),
    ("F", "Finance lock (T-48h) & cost anchoring"),
    ("G1", "Forbidden jargon / nicknames / deprecated URLs / phones (text + images)"),
    ("G2", "TOC-to-page consistency"),
    ("G3", "Sequential heading numbering"),
    ("G4", "Date consistency, historical policies & variable drift"),
    ("G5", "Tax & regulatory terminology lint"),
    ("G6", "Cover / envelope / USB 3-way match & internal_* ban"),
    ("G7", "Standalone pages, signature pinning & stamp parity"),
    ("G8", "Attachment orientation & scale"),
    ("G9", "Cloud/local sync hygiene"),
    ("G10", "Print-vs-electronic margins"),
    ("G11", "Visual contact-sheet eye-check"),
    ("G12", "Physical Page-1 test print sign-off"),
]


# --------------------------------------------------------------------------
# Minimal YAML loader (subset) with PyYAML fallback when available
# --------------------------------------------------------------------------
class ManifestError(Exception):
    pass


def _strip_comment(line: str) -> str:
    out, quote = [], None
    for i, ch in enumerate(line):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            continue
        if ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _split_flow(s: str) -> list:
    parts, depth, quote, cur = [], 0, None, []
    for ch in s:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur))
    return parts


def _scalar(tok: str):
    tok = tok.strip()
    if tok == "" or tok in ("~", "null", "Null", "NULL"):
        return None
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in "'\"":
        body = tok[1:-1]
        if tok[0] == "'":
            return body.replace("''", "'")
        if "\\" not in body:
            return body
        # Minimal double-quote unescape; regex backslashes such as \s are kept literally.
        out, i = [], 0
        esc = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/"}
        while i < len(body):
            ch = body[i]
            if ch == "\\" and i + 1 < len(body):
                nxt = body[i + 1]
                out.append(esc.get(nxt, "\\" + nxt))
                i += 2
                continue
            out.append(ch)
            i += 1
        return "".join(out)
    if tok.startswith("[") and tok.endswith("]"):
        inner = tok[1:-1].strip()
        return [_scalar(p) for p in _split_flow(inner)] if inner else []
    if tok.startswith("{") and tok.endswith("}"):
        inner = tok[1:-1].strip()
        d = {}
        for p in _split_flow(inner):
            k, _, v = p.partition(":")
            d[str(_scalar(k))] = _scalar(v)
        return d
    low = tok.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if re.fullmatch(r"[-+]?\d+", tok):
        return int(tok)
    if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+)([eE][-+]?\d+)?", tok):
        return float(tok)
    return tok


def _key_split(content: str):
    """Return (key, rest) if content is a mapping entry, else None."""
    quote = None
    for i, ch in enumerate(content):
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"') and i == 0:
            quote = ch
            continue
        if ch == ":" and (i + 1 == len(content) or content[i + 1] in " \t"):
            return content[:i].strip().strip("\"'"), content[i + 1:].strip()
    return None


def _mini_yaml(text: str):
    lines = []
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        s = _strip_comment(raw)
        if not s.strip() or s.strip() in ("---", "..."):
            continue
        indent = len(s) - len(s.lstrip(" "))
        lines.append((indent, s.strip()))
    if not lines:
        return {}
    pos = 0

    def parse_block(indent):
        nonlocal pos
        if lines[pos][1].startswith("- ") or lines[pos][1] == "-":
            return parse_seq(indent)
        return parse_map(indent)

    def parse_seq(indent):
        nonlocal pos
        seq = []
        while pos < len(lines) and lines[pos][0] == indent and (lines[pos][1].startswith("- ") or lines[pos][1] == "-"):
            item = lines[pos][1][1:].strip()
            pos += 1
            if item == "":
                if pos < len(lines) and lines[pos][0] > indent:
                    seq.append(parse_block(lines[pos][0]))
                else:
                    seq.append(None)
                continue
            kv = _key_split(item)
            if kv and not item.startswith(("[", "{", "'", '"')):
                # inline first key of a mapping item; rewrite as a virtual map
                sub_indent = indent + 2
                virtual = [(sub_indent, item)]
                while pos < len(lines) and lines[pos][0] > indent and not (
                    lines[pos][0] == sub_indent and False
                ):
                    if lines[pos][0] < sub_indent:
                        break
                    virtual.append(lines[pos])
                    pos += 1
                saved = lines[pos:]
                lines[pos:pos] = []
                # parse virtual mapping
                seq.append(_parse_virtual_map(virtual))
                del saved
            else:
                seq.append(_scalar(item))
        return seq

    def _parse_virtual_map(virtual):
        nonlocal lines, pos
        saved_lines, saved_pos = lines, pos
        lines, pos = virtual, 0
        try:
            return parse_map(virtual[0][0])
        finally:
            lines, pos = saved_lines, saved_pos

    def parse_map(indent):
        nonlocal pos
        m = {}
        while pos < len(lines) and lines[pos][0] == indent:
            content = lines[pos][1]
            kv = _key_split(content)
            if kv is None:
                raise ManifestError(f"YAML: expected 'key: value' but got: {content!r}")
            key, rest = kv
            pos += 1
            if rest in ("|", ">", "|-", ">-", "|+", ">+"):
                block = []
                while pos < len(lines) and lines[pos][0] > indent:
                    block.append(lines[pos][1])
                    pos += 1
                m[key] = ("\n" if rest[0] == "|" else " ").join(block)
            elif rest == "":
                if pos < len(lines) and (lines[pos][0] > indent or (
                        lines[pos][0] == indent and (lines[pos][1].startswith("- ") or lines[pos][1] == "-"))):
                    if lines[pos][0] == indent:
                        m[key] = parse_seq(indent)
                    else:
                        m[key] = parse_block(lines[pos][0])
                else:
                    m[key] = None
            else:
                m[key] = _scalar(rest)
        return m

    result = parse_block(lines[0][0])
    if pos != len(lines):
        raise ManifestError(f"YAML: could not parse near: {lines[pos][1]!r}")
    return result


def load_manifest(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
    else:
        data = None
        try:
            import yaml  # type: ignore
            data = yaml.safe_load(text)
        except ImportError:
            data = None
        except Exception:
            data = None
        if data is None:
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = _mini_yaml(text)
    if not isinstance(data, dict):
        raise ManifestError("Manifest root must be a mapping")
    return data


# --------------------------------------------------------------------------
# HTML document model
# --------------------------------------------------------------------------
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag, attrs=None, parent=None):
        self.tag = tag
        self.attrs = dict(attrs or {})
        self.children = []
        self.parent = parent

    @property
    def classes(self):
        return set((self.attrs.get("class") or "").split())

    def text(self, skip_tags=("script", "style", "template")) -> str:
        parts = []
        for c in self.children:
            if isinstance(c, str):
                parts.append(c)
            elif c.tag not in skip_tags:
                parts.append(c.text(skip_tags))
                if c.tag in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4", "section", "br", "header", "footer"):
                    parts.append("\n")
        return "".join(parts)

    def iter(self):
        for c in self.children:
            if isinstance(c, Node):
                yield c
                yield from c.iter()

    def ancestors(self):
        p = self.parent
        while p is not None:
            yield p
            p = p.parent


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.cur = self.root
        self.styles = []
        self._in_style = False

    def handle_starttag(self, tag, attrs):
        n = Node(tag, [(k, v if v is not None else "") for k, v in attrs], self.cur)
        self.cur.children.append(n)
        if tag == "style":
            self._in_style = True
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        n = Node(tag, [(k, v if v is not None else "") for k, v in attrs], self.cur)
        self.cur.children.append(n)

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False
        node = self.cur
        while node is not self.root and node.tag != tag:
            node = node.parent
        if node is not self.root:
            self.cur = node.parent

    def handle_data(self, data):
        self.cur.children.append(data)
        if self._in_style:
            self.styles.append(data)


def parse_html(path: Path):
    b = _Builder()
    b.feed(path.read_text(encoding="utf-8", errors="replace"))
    return b.root, "\n".join(b.styles)


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------
class Report:
    def __init__(self):
        self.findings = {g: [] for g, _ in GATES}
        self.notes = {g: [] for g, _ in GATES}
        self.skipped = set()

    def add(self, gate, severity, message, where=""):
        self.findings[gate].append({"severity": severity, "message": message, "where": where})

    def note(self, gate, message):
        self.notes[gate].append(message)

    def status(self, gate):
        if gate in self.skipped:
            return SKIP
        sev = [f["severity"] for f in self.findings[gate]]
        if FAIL in sev:
            return FAIL
        if MANUAL in sev:
            return MANUAL
        if WARN in sev:
            return WARN
        return PASS

    def to_dict(self, manifest_path, strict):
        gates = []
        for g, title in GATES:
            gates.append({
                "gate": g, "title": title, "status": self.status(g),
                "findings": self.findings[g], "notes": self.notes[g],
            })
        summary = {s: sum(1 for x in gates if x["status"] == s) for s in (PASS, FAIL, WARN, MANUAL, SKIP)}
        hard = summary[FAIL] > 0 or summary[MANUAL] > 0 or (strict and summary[WARN] > 0)
        return {
            "tool": "bidpro preflight_check",
            "version": VERSION,
            "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "manifest": str(manifest_path),
            "strict": strict,
            "result": "FAIL" if hard else "PASS",
            "summary": summary,
            "gates": gates,
        }


def render_markdown(rep: dict) -> str:
    icon = {PASS: "PASS", FAIL: "FAIL", WARN: "WARN", MANUAL: "MANUAL", SKIP: "SKIP"}
    out = [
        "# Tender Preflight Report",
        "",
        f"- Result: **{rep['result']}**",
        f"- Manifest: `{rep['manifest']}`",
        f"- Generated: {rep['generated_at']}",
        f"- Summary: " + ", ".join(f"{k} {v}" for k, v in rep["summary"].items()),
        "",
        "| Gate | Check | Status |",
        "|---|---|---|",
    ]
    for g in rep["gates"]:
        out.append(f"| {g['gate']} | {g['title']} | {icon[g['status']]} |")
    out.append("")
    for g in rep["gates"]:
        if not g["findings"] and not g["notes"]:
            continue
        out.append(f"## {g['gate']} — {g['title']} ({g['status']})")
        for f in g["findings"]:
            loc = f" ({f['where']})" if f["where"] else ""
            out.append(f"- **{f['severity']}**: {f['message']}{loc}")
        for n in g["notes"]:
            out.append(f"- note: {n}")
        out.append("")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as e:  # pragma: no cover
        return 1, b"", str(e).encode()


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def as_list(v):
    if v is None:
        return []
    if isinstance(v, list):
        return v
    return [v]


def truthy(v):
    return v is True or (isinstance(v, str) and v.lower() in ("true", "yes", "signed", "done"))


IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp", ".webp", ".svg"}


def image_metadata_strings(path: Path) -> list:
    """Extract textual metadata from common image formats without third-party libs."""
    out = [path.name]
    try:
        data = path.read_bytes()
    except OSError:
        return out
    ext = path.suffix.lower()
    if ext == ".svg":
        out.append(data.decode("utf-8", "replace"))
        return out
    if data.startswith(b"\x89PNG"):
        pos = 8
        while pos + 8 <= len(data):
            ln = struct.unpack(">I", data[pos:pos + 4])[0]
            ctype = data[pos + 4:pos + 8]
            chunk = data[pos + 8:pos + 8 + ln]
            if ctype in (b"tEXt", b"zTXt", b"iTXt"):
                if ctype == b"zTXt":
                    import zlib
                    try:
                        k, _, rest = chunk.partition(b"\x00")
                        chunk = k + b" " + zlib.decompress(rest[1:])
                    except Exception:
                        pass
                if ctype == b"iTXt":
                    import zlib
                    try:
                        parts = chunk.split(b"\x00", 5)
                        if len(parts) == 6 and parts[1] == b"\x01":
                            chunk = parts[0] + b" " + zlib.decompress(parts[5])
                    except Exception:
                        pass
                out.append(chunk.replace(b"\x00", b" ").decode("utf-8", "replace"))
            if ctype == b"eXIf":
                out.append(chunk.decode("latin-1", "replace"))
            pos += 12 + ln
            if ctype == b"IEND":
                break
    elif data.startswith(b"\xff\xd8"):
        pos = 2
        while pos + 4 <= len(data):
            if data[pos] != 0xFF:
                break
            marker = data[pos + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                pos += 2
                continue
            if marker == 0xDA:
                break
            ln = struct.unpack(">H", data[pos + 2:pos + 4])[0]
            seg = data[pos + 4:pos + 2 + ln]
            if marker in (0xE1, 0xED, 0xFE) or 0xE0 <= marker <= 0xEF:
                out.append(seg.decode("utf-8", "replace"))
                out.append(seg.decode("utf-16-be", "ignore"))
            pos += 2 + ln
    # printable strings fallback for other formats
    if ext in (".gif", ".tif", ".tiff", ".bmp", ".webp"):
        for m in re.finditer(rb"[\x20-\x7e]{6,}", data[:200000]):
            out.append(m.group().decode("latin-1"))
    return out


def office_metadata_strings(path: Path) -> list:
    out = [path.name]
    if path.suffix.lower() in (".docx", ".xlsx", ".pptx", ".odt"):
        try:
            with zipfile.ZipFile(path) as z:
                for n in z.namelist():
                    if n.startswith("docProps/"):
                        out.append(z.read(n).decode("utf-8", "replace"))
        except Exception:
            pass
    return out


# --------------------------------------------------------------------------
# Context
# --------------------------------------------------------------------------
class Ctx:
    def __init__(self, manifest_path: Path, m: dict, args):
        self.manifest_path = manifest_path
        self.base = manifest_path.parent
        self.m = m
        self.args = args
        self.html_path = self.resolve(self.get("inputs.html"))
        self.pdf_path = self.resolve(self.get("inputs.pdf"))
        self.usb_dir = self.resolve(self.get("inputs.usb_dir"))
        self.envelope_path = self.resolve(self.get("inputs.envelope_text"))
        self.root = None
        self.css = ""
        self.html_text = ""
        self.pdf_pages = []  # list of page texts
        self.pdf_full = ""
        if self.html_path and self.html_path.exists():
            self.root, self.css = parse_html(self.html_path)
            self.html_text = self.root.text()
        if self.pdf_path and self.pdf_path.exists() and shutil.which("pdftotext"):
            rc, out, _ = run(["pdftotext", "-layout", str(self.pdf_path), "-"])
            if rc == 0:
                self.pdf_full = out.decode("utf-8", "replace")
                self.pdf_pages = self.pdf_full.split("\f")
                if self.pdf_pages and not self.pdf_pages[-1].strip():
                    self.pdf_pages.pop()

    def get(self, dotted, default=None):
        cur = self.m
        for k in dotted.split("."):
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur

    def resolve(self, p):
        if not p:
            return None
        p = Path(str(p))
        return p if p.is_absolute() else (self.base / p)

    @property
    def doc_text(self):
        return self.html_text + "\n" + self.pdf_full


# --------------------------------------------------------------------------
# Gates
# --------------------------------------------------------------------------
def gate_m0(ctx: Ctx, rep: Report):
    a = ctx.get("alignment", {}) or {}
    if not truthy(a.get("kickoff_brief_completed")):
        rep.add("M0", FAIL, "Day-0 1-page kickoff alignment brief not recorded as completed.")
    if not truthy(a.get("owner_alignment_signed")):
        rep.add("M0", FAIL, "15-minute owner alignment sign-off missing; do not draft before it.")
    if truthy(a.get("first_time_tender_type")) and not truthy(a.get("first_time_buffer_doubled")):
        rep.add("M0", WARN, "First run of a new tender type: double the review buffers.")
    flags = as_list(a.get("blind_spot_flags"))
    open_flags = [f for f in flags if isinstance(f, dict) and not truthy(f.get("resolved"))]
    for f in open_flags:
        rep.add("M0", WARN, f"Open blind-spot flag: {f.get('flag', f)}")
    if flags:
        rep.note("M0", f"{len(flags)} blind-spot flag(s) recorded, {len(open_flags)} open.")


SIGNOFF_KEYS = ["finance_tax", "technical_cost", "visual_print", "scope_usb_sync", "final_qa"]


def gate_signoffs(ctx: Ctx, rep: Report):
    s = ctx.get("signoffs", {}) or {}
    for k in SIGNOFF_KEYS:
        if not truthy(s.get(k)):
            rep.add("S", FAIL, f"Domain sign-off missing: {k}")


def gate_finance(ctx: Ctx, rep: Report):
    f = ctx.get("finance_lock", {}) or {}
    for k in ("margin_floor_locked", "payment_tax_terms_locked", "compliance_templates_locked"):
        if not truthy(f.get(k)):
            rep.add("F", FAIL, f"T-48h finance lock incomplete: {k}")
    ca = ctx.get("cost_anchoring", {}) or {}
    if not ca.get("source"):
        rep.add("F", FAIL, "Cost anchoring source missing (live inventory/ERP cost table + OEM specs).")
    if not truthy(ca.get("all_lines_anchored")):
        rep.add("F", FAIL, "Not all BOM/spare-parts price lines are anchored to sourced costs.")
    va = ctx.get("value_adds", {}) or {}
    freebies = as_list(va.get("volunteered_free_promises"))
    for x in freebies:
        rep.add("F", FAIL, f"Volunteered non-mandatory free promise in bid: {x}")
    text = ctx.doc_text
    for m in re.finditer(r"(?i)\b(free of charge|at no (extra )?cost|complimentary|provided free)\b|免费", text):
        rep.add("F", WARN, f"Possible freebie wording in bid text: '{norm_ws(m.group())}'. Confirm it is contractually mandatory or move it to clarification chips.")
    reserved = as_list(va.get("reserved_for_clarification"))
    if reserved:
        rep.note("F", f"{len(reserved)} optional value-add(s) reserved for clarification rounds.")


def load_forbidden(ctx: Ctx, rep: Report):
    fb = ctx.get("forbidden", {}) or {}
    terms = []
    shared = ctx.resolve(fb.get("shared_terms_file"))
    if shared:
        if shared.exists():
            for line in shared.read_text(encoding="utf-8").splitlines():
                line = line.split("#", 1)[0].strip() if not line.strip().startswith("#") else ""
                if line:
                    terms.append(("shared", line))
            rep.note("G1", f"Shared forbidden-term config loaded: {shared.name} (also used by text templates and chart scripts).")
        else:
            rep.add("G1", FAIL, f"Shared forbidden-term config not found: {shared}")
    elif truthy(fb.get("require_shared_terms_file", True)):
        rep.add("G1", FAIL, "No shared forbidden-term config declared (forbidden.shared_terms_file). Text templates and chart scripts must consume one shared list.")
    for key in ("terms", "nicknames", "deprecated_urls", "phones"):
        for t in as_list(fb.get(key)):
            terms.append((key, str(t)))
    return terms


def _term_regex(term: str):
    if term.startswith("re:"):
        return re.compile(term[3:], re.IGNORECASE)
    digits = re.sub(r"\D", "", term)
    if digits and len(digits) >= 7 and re.fullmatch(r"[\d\s+\-()]+", term):
        # phone: allow separators between digits
        return re.compile(r"[\s\-()]*".join(map(re.escape, digits)))
    return re.compile(re.escape(term), re.IGNORECASE)


def gate1(ctx: Ctx, rep: Report):
    terms = load_forbidden(ctx, rep)
    compiled = [(src, t, _term_regex(t)) for src, t in terms]
    if not compiled:
        rep.add("G1", WARN, "Forbidden-term list is empty.")

    seen_hits = set()

    def scan(label, text, where):
        for src, t, rx in compiled:
            if rx.search(text or ""):
                key = (src, t, where)
                if key in seen_hits:
                    continue
                seen_hits.add(key)
                rep.add("G1", FAIL, f"Forbidden {src} term '{t}' found", where)

    if ctx.html_path and ctx.html_path.exists():
        raw = ctx.html_path.read_text(encoding="utf-8", errors="replace")
        scan("html", ctx.html_text, ctx.html_path.name)
        # attributes such as alt/title/meta can carry internal names
        for attr in re.findall(r'(?:alt|title|content|aria-label)="([^"]*)"', raw):
            scan("html-attr", attr, ctx.html_path.name + " attribute")
    if ctx.pdf_full:
        scan("pdf", ctx.pdf_full, ctx.pdf_path.name)
    if ctx.envelope_path and ctx.envelope_path.exists():
        scan("envelope", ctx.envelope_path.read_text(encoding="utf-8", errors="replace"), ctx.envelope_path.name)

    # images
    images = []
    search_dirs = []
    if ctx.html_path:
        search_dirs.append(ctx.html_path.parent)
        if ctx.root is not None:
            for n in ctx.root.iter():
                if n.tag in ("img", "image", "object", "embed"):
                    src = n.attrs.get("src") or n.attrs.get("href") or n.attrs.get("data") or ""
                    if src and not src.startswith(("data:", "http:", "https:")):
                        p = (ctx.html_path.parent / src).resolve()
                        if p.exists() and p not in images:
                            images.append(p)
                if n.tag == "svg":
                    scan("svg", n.text(skip_tags=()), "inline svg")
    if ctx.usb_dir and ctx.usb_dir.exists():
        search_dirs.append(ctx.usb_dir)
    extra = ctx.resolve(ctx.get("inputs.assets_dir"))
    if extra:
        search_dirs.append(extra)
    for d in search_dirs:
        if d.exists():
            for p in d.rglob("*"):
                if p.is_file() and p.suffix.lower() in IMAGE_EXT and p not in images:
                    images.append(p)
            for p in d.rglob("*"):
                if p.is_file():
                    scan("filename", p.name, str(p.relative_to(d)))
                    if p.suffix.lower() in (".docx", ".xlsx", ".pptx", ".odt"):
                        for s in office_metadata_strings(p):
                            scan("office-metadata", s, str(p.relative_to(d)))

    # PDF embedded images
    tmp_imgs = []
    tmpdir = None
    if ctx.pdf_path and ctx.pdf_path.exists() and shutil.which("pdfimages"):
        import tempfile
        tmpdir = Path(tempfile.mkdtemp(prefix="preflight_pdfimg_"))
        run(["pdfimages", "-png", str(ctx.pdf_path), str(tmpdir / "img")])
        tmp_imgs = sorted(tmpdir.glob("*.png"))
        images.extend(tmp_imgs)

    ocr_mode = ctx.args.ocr
    ocr_ok = shutil.which("tesseract") is not None
    ocr_done = 0
    for img in images:
        for s in image_metadata_strings(img):
            scan("image-metadata", s, img.name)
        if ocr_mode != "off" and ocr_ok and img.suffix.lower() != ".svg":
            rc, out, _ = run(["tesseract", str(img), "stdout"], timeout=60)
            if rc == 0:
                ocr_done += 1
                scan("image-ocr", out.decode("utf-8", "replace"), img.name)
    if tmpdir:
        shutil.rmtree(tmpdir, ignore_errors=True)

    if images:
        if ocr_mode == "off":
            rep.add("G1", WARN, f"{len(images)} image(s): OCR disabled; metadata and filenames scanned only.")
        elif not ocr_ok:
            sev = FAIL if ocr_mode == "on" else WARN
            rep.add("G1", sev, f"{len(images)} image(s) found but OCR engine (tesseract) is not installed; image metadata and filenames scanned. Install tesseract or eye-check images for baked-in internal terms.")
        else:
            rep.note("G1", f"OCR scanned {ocr_done}/{len(images)} image(s); metadata scanned for all.")
    else:
        rep.note("G1", "No images found to scan.")


HEADING_TAGS = {"h1", "h2", "h3", "h4"}
NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?(?=\s|$)")


def collect_headings(ctx: Ctx):
    heads = []
    if ctx.root is None:
        return heads
    for n in ctx.root.iter():
        if n.tag in HEADING_TAGS and "toc-title" not in n.classes:
            t = norm_ws(n.text())
            heads.append((n, t))
    return heads


def gate3(ctx: Ctx, rep: Report):
    if ctx.root is None and ctx.pdf_pages:
        return gate3_pdf(ctx, rep)
    if ctx.root is None:
        rep.add("G3", WARN, "No HTML source available for heading numbering check.")
        return
    heads = collect_headings(ctx)
    counters = {}
    seen = {}
    numbered = 0
    for n, t in heads:
        m = NUM_RE.match(t)
        if not m:
            continue
        numbered += 1
        parts = tuple(int(x) for x in m.group(1).split("."))
        if parts in seen:
            rep.add("G3", FAIL, f"Duplicate section number {'.'.join(map(str, parts))}: '{t}' (first at '{seen[parts]}')")
            continue
        seen[parts] = t
        parent = parts[:-1]
        expected = counters.get(parent, 0) + 1
        if parts[-1] != expected:
            kind = "skipped" if parts[-1] > expected else "out of order"
            rep.add("G3", FAIL, f"Section number {'.'.join(map(str, parts))} {kind}; expected {'.'.join(map(str, parent + (expected,)))}: '{t}'")
        counters[parent] = max(parts[-1], counters.get(parent, 0)) if parts[-1] >= expected else expected
        # reset deeper counters
        for k in list(counters):
            if len(k) > len(parts) and k[:len(parts)] == parts:
                del counters[k]
    rep.note("G3", f"{numbered} numbered heading(s) checked.")


def gate3_pdf(ctx: Ctx, rep: Report):
    seen, counters, numbered = {}, {}, 0
    for line in ctx.pdf_full.splitlines():
        t = norm_ws(line)
        m = re.match(r"^(\d+(?:\.\d+)*)\.?\s+[A-Z\u4e00-\u9fff]", t)
        if not m or "...." in line or re.search(r"\s\d+$", t):
            continue
        numbered += 1
        parts = tuple(int(x) for x in m.group(1).split("."))
        if parts in seen:
            rep.add("G3", FAIL, f"Duplicate section number {'.'.join(map(str, parts))} in PDF: '{t}'")
            continue
        seen[parts] = t
        parent = parts[:-1]
        expected = counters.get(parent, 0) + 1
        if parts[-1] != expected:
            rep.add("G3", FAIL, f"Section number {'.'.join(map(str, parts))} not sequential in PDF: '{t}'")
        counters[parent] = max(parts[-1], expected)
    rep.note("G3", f"{numbered} numbered heading line(s) checked in PDF.")


def _find_by_id(root, ident):
    for n in root.iter():
        if n.attrs.get("id") == ident:
            return n
    return None


def _page_of(node):
    if node is None:
        return None
    if node.attrs.get("data-page"):
        return node.attrs["data-page"]
    for a in node.ancestors():
        if a.attrs.get("data-page"):
            return a.attrs["data-page"]
    return None


def _pdf_page_of_heading(ctx, title):
    key = norm_ws(title).lower()
    hits = []
    for i, page in enumerate(ctx.pdf_pages, 1):
        for line in page.splitlines():
            l = norm_ws(line).lower()
            if l == key or (l.startswith(key) and len(l) - len(key) < 4):
                hits.append(i)
                break
    return hits


def gate2(ctx: Ctx, rep: Report):
    entries = []
    if ctx.root is not None:
        toc = None
        for n in ctx.root.iter():
            if "toc" in n.classes or n.attrs.get("id") == "toc" or n.tag == "nav" and "toc" in (n.attrs.get("role") or ""):
                toc = n
                break
        if toc is None:
            rep.add("G2", FAIL, "No table of contents found (expected element with class 'toc').")
            return
        for n in toc.iter():
            if n.tag in ("li", "a", "tr", "div", "p") and ("toc-entry" in n.classes or n.tag == "a"):
                if n.tag != "a" and any(c.tag == "a" for c in n.iter()):
                    continue
                title_node = None
                page = n.attrs.get("data-toc-page")
                href = n.attrs.get("href", "")
                text = norm_ws(n.text())
                if n.tag != "a":
                    for c in n.iter():
                        if c.tag == "a":
                            href = c.attrs.get("href", "")
                            page = page or c.attrs.get("data-toc-page")
                if page is None:
                    m = re.search(r"(?:\.{2,}|\s)(\d+)\s*$", text)
                    if m:
                        page = m.group(1)
                        text = text[:m.start()].strip(" .")
                title = re.sub(r"\.{2,}\s*\d*\s*$", "", text).strip()
                entries.append({"title": title, "page": page, "href": href})
    if not entries:
        if ctx.root is not None:
            rep.add("G2", FAIL, "TOC contains no entries.")
        else:
            rep.add("G2", WARN, "No HTML TOC available; TOC check skipped.")
        return
    titles = {}
    for e in entries:
        k = e["title"].lower()
        if k in titles:
            rep.add("G2", FAIL, f"Duplicate TOC entry: '{e['title']}'")
        titles[k] = e
        if e["page"] in (None, ""):
            rep.add("G2", FAIL, f"TOC entry has no page number: '{e['title']}'")
            continue
        actual = None
        if ctx.pdf_pages:
            hits = _pdf_page_of_heading(ctx, e["title"])
            if hits:
                actual = str(hits[-1]) if len(hits) > 1 else str(hits[0])
                if str(e["page"]) in [str(h) for h in hits]:
                    actual = str(e["page"])
            else:
                rep.add("G2", WARN, f"TOC entry '{e['title']}' not found as a heading line in PDF text.")
        elif ctx.root is not None and e["href"].startswith("#"):
            target = _find_by_id(ctx.root, e["href"][1:])
            if target is None:
                rep.add("G2", FAIL, f"TOC entry '{e['title']}' points to missing anchor {e['href']}")
                continue
            actual = _page_of(target)
            if actual is None:
                rep.add("G2", WARN, f"Target of TOC entry '{e['title']}' has no page marker (data-page).")
        if actual is not None and str(actual) != str(e["page"]):
            rep.add("G2", FAIL, f"TOC page mismatch for '{e['title']}': TOC says {e['page']}, document has {actual}")
    # headings missing from TOC
    if ctx.root is not None:
        toc_titles = set(titles)
        for n, t in collect_headings(ctx):
            if n.tag == "h1" and NUM_RE.match(t) and t.lower() not in toc_titles:
                rep.add("G2", FAIL, f"Top-level heading missing from TOC: '{t}'")
    rep.note("G2", f"{len(entries)} TOC entrie(s) checked against {'PDF pages' if ctx.pdf_pages else 'HTML page markers'}.")


DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
VAR_RE = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}|\$\{\s*([\w.\-]+)\s*\}|\[\[\s*([\w.\-]+)\s*\]\]")


def gate4(ctx: Ctx, rep: Report):
    d = ctx.get("dates", {}) or {}
    tender_date = str(d.get("tender_date") or ctx.get("tender.tender_date") or "")
    allow = {}
    for item in as_list(d.get("historical_policy_allowlist")):
        if isinstance(item, dict):
            allow[norm_ws(str(item.get("document", ""))).lower()] = str(item.get("effective_date", ""))
    if ctx.root is None:
        if ctx.pdf_full and tender_date:
            dates = set(DATE_RE.findall(ctx.pdf_full))
            unexpected = sorted(x for x in dates if x != tender_date and x not in allow.values())
            if unexpected:
                rep.add("G4", WARN, f"PDF contains dates other than tender date {tender_date}: {', '.join(unexpected)} (verify manually).")
        else:
            rep.add("G4", WARN, "No HTML source; date structure check limited.")
    else:
        header_dates = []
        for n in ctx.root.iter():
            if n.attrs.get("data-header-date"):
                header_dates.append(n.attrs["data-header-date"].strip())
        if not header_dates:
            rep.add("G4", WARN, "No header date marker (data-header-date) found.")
        for hd in header_dates:
            if tender_date and hd != tender_date:
                rep.add("G4", FAIL, f"Header date {hd} differs from tender date {tender_date}")
        checked = 0
        for n in ctx.root.iter():
            sd = n.attrs.get("data-signature-date")
            if sd is None:
                continue
            checked += 1
            sd = sd.strip()
            doc = n.attrs.get("data-doc") or n.attrs.get("id") or n.tag
            is_hist = n.attrs.get("data-doc-type") == "historical-policy"
            if is_hist:
                key = norm_ws(n.attrs.get("data-policy-name") or doc).lower()
                if key not in allow:
                    rep.add("G4", FAIL, f"Historical policy '{doc}' not in dates.historical_policy_allowlist")
                elif sd != allow[key]:
                    rep.add("G4", FAIL, f"Historical policy '{doc}' shows date {sd}; allowlisted effective date is {allow[key]}")
                continue
            if tender_date and sd != tender_date:
                rep.add("G4", FAIL, f"Signature date {sd} on '{doc}' differs from tender date {tender_date}")
            for hd in set(header_dates):
                if sd != hd:
                    rep.add("G4", FAIL, f"Signature date {sd} on '{doc}' differs from header date {hd}")
        rep.note("G4", f"{checked} signature date(s) checked; {len(allow)} historical policy allowlist entrie(s).")

    # variable drift
    v = ctx.get("variables", {}) or {}
    sources = []
    if ctx.html_path and ctx.html_path.exists():
        sources.append((ctx.html_path.name, ctx.html_path.read_text(encoding="utf-8", errors="replace")))
    if ctx.pdf_full:
        sources.append((ctx.pdf_path.name, ctx.pdf_full))
    if ctx.envelope_path and ctx.envelope_path.exists():
        sources.append((ctx.envelope_path.name, ctx.envelope_path.read_text(encoding="utf-8", errors="replace")))
    if ctx.usb_dir and ctx.usb_dir.exists():
        for p in ctx.usb_dir.rglob("*"):
            if p.is_file() and p.suffix.lower() in (".html", ".htm", ".txt", ".md", ".csv"):
                sources.append((p.name, p.read_text(encoding="utf-8", errors="replace")))
    for name, text in sources:
        unresolved = sorted({next(g for g in m.groups() if g) for m in VAR_RE.finditer(text)})
        if unresolved:
            rep.add("G4", FAIL, f"Unresolved template variable(s): {', '.join(unresolved)}", name)
        for stale in as_list(v.get("stale_values")):
            if str(stale) and str(stale).lower() in text.lower():
                rep.add("G4", FAIL, f"Stale value from a previous tender/client found: '{stale}'", name)
    required = as_list(v.get("required")) or ["tender_date", "client_name", "tender_id"]
    values = {
        "tender_date": tender_date,
        "client_name": ctx.get("tender.client_name"),
        "tender_id": ctx.get("tender.tender_id"),
    }
    doc = ctx.doc_text
    for r in required:
        val = values.get(str(r))
        if not val:
            rep.add("G4", WARN, f"Required template variable '{r}' has no value in manifest.")
        elif ctx.root is not None or ctx.pdf_full:
            if str(val).lower() not in doc.lower():
                rep.add("G4", FAIL, f"Required template value for '{r}' not found in bid: '{val}'")


def _load_pack_rules(path: Path):
    text = path.read_text(encoding="utf-8")
    rules = []
    blocks = re.findall(r"```ya?ml\s*\n(.*?)```", text, re.S)
    if path.suffix.lower() in (".yaml", ".yml", ".json"):
        blocks = [text]
    for b in blocks:
        data = None
        try:
            import yaml  # type: ignore
            data = yaml.safe_load(b)
        except Exception:
            data = None
        if data is None:
            try:
                data = json.loads(b)
            except Exception:
                data = _mini_yaml(b)
        if isinstance(data, dict):
            rules.extend(as_list(data.get("rules")))
        elif isinstance(data, list):
            rules.extend(data)
    return [r for r in rules if isinstance(r, dict)]


def gate5(ctx: Ctx, rep: Report):
    tax = ctx.get("tax", {}) or {}
    rules = []
    pack = tax.get("pack")
    if pack:
        p = Path(str(pack))
        candidates = []
        if p.suffix:
            candidates.append(ctx.resolve(p))
        else:
            skill_dir = Path(__file__).resolve().parent.parent
            candidates += [skill_dir / "references" / "tax-packs" / f"{pack}.md", ctx.base / "tax-packs" / f"{pack}.md"]
        pack_path = next((c for c in candidates if c and c.exists()), None)
        if pack_path is None:
            rep.add("G5", FAIL, f"Tax pack not found: {pack}")
        else:
            pr = _load_pack_rules(pack_path)
            rules += [(f"pack:{pack_path.stem}", r) for r in pr]
            rep.note("G5", f"Tax pack '{pack_path.name}' loaded with {len(pr)} rule(s).")
    else:
        rep.add("G5", WARN, "No country tax pack selected (tax.pack).")
    rules += [("manifest", r) for r in as_list(tax.get("rules")) if isinstance(r, dict)]
    text = ctx.doc_text
    if ctx.usb_dir and ctx.usb_dir.exists():
        for p in ctx.usb_dir.rglob("*"):
            if p.is_file() and p.suffix.lower() in (".html", ".htm", ".txt", ".md"):
                text += "\n" + p.read_text(encoding="utf-8", errors="replace")
    for src, r in rules:
        pat = r.get("pattern")
        if not pat:
            continue
        try:
            rx = re.compile(str(pat))
        except re.error as e:
            rep.add("G5", FAIL, f"Invalid regex in rule {r.get('id', '?')} ({src}): {e}")
            continue
        sev = WARN if str(r.get("severity", "fail")).lower() == "warn" else FAIL
        typ = str(r.get("type", "forbid")).lower()
        msg = r.get("message", "")
        if typ == "require":
            if not rx.search(text):
                rep.add("G5", sev, f"[{src}/{r.get('id', '?')}] required wording missing. {msg}")
        else:
            m = rx.search(text)
            if m:
                rep.add("G5", sev, f"[{src}/{r.get('id', '?')}] forbidden wording '{norm_ws(m.group())}'. {msg}")
    rep.note("G5", f"{len(rules)} tax/regulatory rule(s) evaluated.")


def _decl_list(text: str, marker: str) -> list:
    lines = [l.rstrip() for l in (text or "").splitlines()]
    start = None
    for i, l in enumerate(lines):
        if marker.lower() in l.lower():
            start = i + 1
            break
    if start is None:
        return []
    items = []
    for l in lines[start:]:
        if not l.strip():
            if items:
                break
            continue
        items.append(re.sub(r"^\s*[-*•]\s*", "", l).rstrip())
    return items


def gate6(ctx: Ctx, rep: Report):
    c = ctx.get("consistency", {}) or {}
    marker = str(c.get("declaration_marker") or "USB CONTENTS")
    cover = None
    if ctx.root is not None:
        for n in ctx.root.iter():
            if "cover-declaration" in n.classes or "data-cover-declaration" in n.attrs:
                cover = n.attrs.get("data-cover-declaration") or n.text()
                break
    if cover is None and ctx.pdf_pages:
        cover = ctx.pdf_pages[0]
    cover_items = _decl_list(cover or "", marker) if cover is not None else []
    if c.get("cover_declaration"):
        cover_items = [str(x) for x in as_list(c.get("cover_declaration"))]
    env_items = []
    if ctx.envelope_path and ctx.envelope_path.exists():
        env_text = ctx.envelope_path.read_text(encoding="utf-8", errors="replace")
        env_items = _decl_list(env_text, marker) or [l.strip() for l in env_text.splitlines() if l.strip()]
    else:
        rep.add("G6", FAIL, "Envelope text not available (inputs.envelope_text).")
    usb_items = []
    if ctx.usb_dir and ctx.usb_dir.exists():
        usb_items = sorted(p.name for p in ctx.usb_dir.iterdir())
    else:
        rep.add("G6", FAIL, "USB directory not available (inputs.usb_dir).")

    def cmp(a_name, a, b_name, b):
        if a == b:
            return
        rep.add("G6", FAIL, f"{a_name} vs {b_name} differ: {a_name}={a} | {b_name}={b}")

    if cover is None and not c.get("cover_declaration"):
        rep.add("G6", FAIL, "Cover declaration not found (element with class 'cover-declaration').")
    elif not cover_items:
        rep.add("G6", FAIL, f"Cover declaration has no list under marker '{marker}'.")
    if cover_items and env_items:
        cmp("cover", cover_items, "envelope", env_items)
    if cover_items and usb_items:
        cmp("cover", cover_items, "USB tree", usb_items)
    if env_items and usb_items and not cover_items:
        cmp("envelope", env_items, "USB tree", usb_items)
    expected = [str(x) for x in as_list(c.get("usb_expected_entries"))]
    if expected and usb_items and expected != usb_items:
        rep.add("G6", FAIL, f"USB tree differs from consistency.usb_expected_entries: {usb_items}")

    if ctx.usb_dir and ctx.usb_dir.exists():
        prefixes = [str(x).lower() for x in as_list(c.get("internal_prefixes"))] or ["internal_", "internal-"]
        bad = []
        for p in ctx.usb_dir.rglob("*"):
            nm = p.name.lower()
            if any(nm.startswith(pre) for pre in prefixes):
                bad.append(str(p.relative_to(ctx.usb_dir)))
        for b in bad:
            rep.add("G6", FAIL, f"Internal file/folder inside USB delivery tree: {b}")
        rep.note("G6", f"USB tree scanned for internal_* entries: {len(bad)} found.")
    rep.note("G6", f"cover={cover_items} envelope={env_items} usb={usb_items}")


def gate7(ctx: Ctx, rep: Report):
    if ctx.root is None:
        rep.add("G7", WARN, "No HTML source; standalone/signature structure must be checked on the contact sheet.")
        return
    sd = ctx.get("standalone_documents", {}) or {}
    required = [norm_ws(str(x)).lower() for x in as_list(sd.get("required"))]
    found = {}
    pages_used = {}
    for n in ctx.root.iter():
        if "standalone-doc" in n.classes:
            name = n.attrs.get("data-doc") or n.attrs.get("id") or "?"
            found[norm_ws(name).lower()] = n
            pg = _page_of(n)
            if pg:
                pages_used.setdefault(pg, []).append(name)
            sigs = [c for c in n.iter() if "signature-block" in c.classes]
            if not sigs:
                if not truthy(sd.get("allow_unsigned")) or n.attrs.get("data-unsigned") != "true":
                    rep.add("G7", FAIL, f"Standalone document '{name}' has no signature block.")
            for s in sigs:
                if s.attrs.get("data-pinned") != "bottom":
                    rep.add("G7", FAIL, f"Signature block on '{name}' is not pinned to the bottom (data-pinned='bottom').")
                # signature block should be last content element
                parent = s.parent
                following = []
                seen = False
                for c in parent.children:
                    if c is s:
                        seen = True
                        continue
                    if seen and isinstance(c, Node) and "page-footer" not in c.classes:
                        following.append(c.tag)
                    elif seen and isinstance(c, str) and c.strip():
                        following.append("text")
                if following:
                    rep.add("G7", WARN, f"Content follows the signature block on '{name}': {following}")
            # nested standalone or page split markers
            if n.attrs.get("data-split") == "true":
                rep.add("G7", FAIL, f"Standalone document '{name}' is marked as split across pages.")
    for pg, names in pages_used.items():
        if len(names) > 1:
            rep.add("G7", FAIL, f"Standalone documents share page {pg}: {names}")
    for r in required:
        if r not in found:
            rep.add("G7", FAIL, f"Required standalone document missing: {r}")
    rep.note("G7", f"{len(found)} standalone document(s) found; {len(required)} required.")

    # stamp parity
    plan = ctx.get("stamp_plan", {}) or {}
    orig = str(plan.get("print_original_tender_pages", "")).lower()
    if orig and orig not in ("wet-ink-blank", "blank"):
        rep.add("G7", FAIL, f"Print Original tender signature pages must be blank wet-ink slots, got '{orig}'.")
    for k in ("print_copy_tender_pages", "electronic_tender_pages"):
        v = str(plan.get(k, "")).lower()
        if v and v not in ("signed-sealed", "signed+sealed"):
            rep.add("G7", FAIL, f"{k} must carry authorized signature + company seal, got '{v}'.")
    hist = str(plan.get("historical_policy_pages", "")).lower()
    if hist and hist not in ("identical-all-versions", "identical"):
        rep.add("G7", FAIL, "Historical corporate policy pages must carry identical signature/seal on Original, Copies and Electronic.")
    for n in ctx.root.iter():
        if "signature-block" not in n.classes:
            continue
        stamp = n.attrs.get("data-stamp", "")
        owner = None
        for a in [n] + list(n.ancestors()):
            if "standalone-doc" in a.classes:
                owner = a
                break
        is_hist = owner is not None and owner.attrs.get("data-doc-type") == "historical-policy"
        if is_hist and stamp not in ("historical-identical", "signed-sealed"):
            rep.add("G7", FAIL, f"Historical policy signature block should be stamped identically on all versions (data-stamp='historical-identical'), got '{stamp}'.")
    if not plan:
        rep.add("G7", WARN, "No stamp_plan declared in manifest.")


def gate8(ctx: Ctx, rep: Report):
    if ctx.root is None:
        rep.add("G8", WARN, "No HTML source; attachment scale must be checked on the contact sheet.")
        return
    tol = float(ctx.get("attachments.id_scale_tolerance", 0.05) or 0.05)
    count = 0
    for n in ctx.root.iter():
        kind = n.attrs.get("data-attachment-kind")
        if not kind:
            continue
        count += 1
        name = n.attrs.get("data-attachment-name") or n.attrs.get("id") or kind
        render = n.attrs.get("data-render", "")
        orient = n.attrs.get("data-orientation", "")
        if kind == "a4-document":
            if render != "full-page":
                rep.add("G8", FAIL, f"A4 document attachment '{name}' is not rendered full-page (data-render='{render}').")
            if orient not in ("portrait", "landscape"):
                rep.add("G8", FAIL, f"A4 document attachment '{name}' has no declared orientation (portrait/landscape).")
        elif kind in ("physical-id", "booklet"):
            if render != "1:1":
                rep.add("G8", FAIL, f"Physical ID/booklet '{name}' must be rendered at 1:1 physical size, got data-render='{render}'.")
            pw, rw = n.attrs.get("data-physical-width-mm"), n.attrs.get("data-rendered-width-mm")
            if pw and rw:
                try:
                    pw, rw = float(pw), float(rw)
                    if pw > 0 and abs(rw - pw) / pw > tol:
                        rep.add("G8", FAIL, f"Physical ID/booklet '{name}' rendered at {rw} mm vs physical {pw} mm (>{int(tol*100)}% deviation).")
                except ValueError:
                    rep.add("G8", WARN, f"Non-numeric size on '{name}'.")
            else:
                rep.add("G8", WARN, f"Physical ID/booklet '{name}' lacks physical/rendered width for scale verification.")
        else:
            rep.add("G8", WARN, f"Unknown attachment kind '{kind}' on '{name}'.")
    rep.note("G8", f"{count} attachment(s) checked.")


CONFLICT_RE = re.compile(r"( \(\d+\))(\.[^.]+)?$|^copy of ", re.IGNORECASE)
SUPERSEDED_RE = re.compile(r"(^~\$)|(~$)|(\.(bak|old|tmp)$)|([_\- ](old|superseded|draft|deprecated|backup|prev|previous))(\.[^.]+)?$", re.IGNORECASE)
JUNK = {".ds_store", "thumbs.db", "desktop.ini"}


def gate9(ctx: Ctx, rep: Report):
    dirs = []
    if ctx.usb_dir and ctx.usb_dir.exists():
        dirs.append(("usb", ctx.usb_dir))
    wd = ctx.resolve(ctx.get("inputs.working_dir"))
    if wd and wd.exists():
        dirs.append(("working", wd))
    if ctx.html_path:
        dirs.append(("source", ctx.html_path.parent))
    seen = set()
    total = 0
    for label, d in dirs:
        rp = d.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        for p in rp.rglob("*"):
            if p.resolve() in seen:
                continue
            seen.add(p.resolve())
            total += 1
            nm = p.name
            rel = f"{label}:{p.relative_to(rp)}"
            if CONFLICT_RE.search(nm):
                rep.add("G9", FAIL, f"Sync conflict copy: {nm}", rel)
            elif SUPERSEDED_RE.search(nm):
                rep.add("G9", FAIL, f"Superseded/temporary leftover file: {nm}", rel)
            elif nm.lower() in JUNK:
                rep.add("G9", WARN, f"OS metadata junk file: {nm}", rel)
    if not dirs:
        rep.add("G9", WARN, "No folders available for sync hygiene check.")
    rep.note("G9", f"{total} filesystem entrie(s) scanned.")


def _len_mm(v: str):
    m = re.match(r"^\s*([\d.]+)\s*(mm|cm|in|pt|px)?\s*$", v or "")
    if not m:
        return None
    x = float(m.group(1))
    u = m.group(2) or "px"
    return {"mm": x, "cm": x * 10, "in": x * 25.4, "pt": x * 25.4 / 72, "px": x * 25.4 / 96}[u]


def _css_page_margins(css: str, track: str | None):
    """Return dict(top,right,bottom,left) in mm from @page rules; prefer rules scoped to the track."""
    rules = re.findall(r"@page([^{]*)\{([^}]*)\}", css, re.S)
    # Later @page rules override earlier ones in the cascade: scan in reverse so the
    # dual-track stylesheet injected at the end of <head> wins over the source defaults.
    rules = list(reversed(rules))
    chosen = None
    for sel, body in rules:
        if "margin" not in body:
            continue
        if track and f'data-track="{track}"' in sel.replace("'", '"'):
            chosen = body
            break
        if chosen is None and "data-track" not in sel:
            chosen = body
    if chosen is None and rules:
        for sel, body in rules:
            if "margin" in body:
                chosen = body
    if chosen is None:
        return None
    m = re.search(r"margin\s*:\s*([^;]+)", chosen)
    if not m:
        vals = {}
        for side in ("top", "right", "bottom", "left"):
            mm = re.search(rf"margin-{side}\s*:\s*([^;]+)", chosen)
            if mm:
                vals[side] = _len_mm(mm.group(1))
        return vals if len(vals) == 4 else None
    parts = m.group(1).split()
    vals = [_len_mm(p) for p in parts]
    if any(v is None for v in vals):
        return None
    if len(vals) == 1:
        t = r = b = l = vals[0]
    elif len(vals) == 2:
        t = b = vals[0]; r = l = vals[1]
    elif len(vals) == 3:
        t, r, b = vals; l = r
    else:
        t, r, b, l = vals[:4]
    return {"top": t, "right": r, "bottom": b, "left": l}


def _pdf_margin_hint(ctx: Ctx):
    if not (ctx.pdf_path and ctx.pdf_path.exists() and shutil.which("pdfinfo")):
        return None
    rc, out, _ = run(["pdfinfo", "-f", "1", "-l", "1", "-box", str(ctx.pdf_path)])
    return out.decode("utf-8", "replace") if rc == 0 else None


def gate10(ctx: Ctx, rep: Report):
    mg = ctx.get("margins", {}) or {}
    tracks = []
    declared = ctx.get("output.track")
    outs = ctx.get("output.tracks", {}) or {}
    if isinstance(outs, dict) and outs:
        for tr, path in outs.items():
            p = ctx.resolve(path)
            if p and p.exists():
                if p.suffix.lower() in (".html", ".htm"):
                    _, css = parse_html(p)
                    tracks.append((tr, css, p.name))
            else:
                rep.add("G10", FAIL, f"Declared {tr} track output not found: {path}")
    if not tracks and ctx.css:
        tracks.append((declared or "source", ctx.css, ctx.html_path.name if ctx.html_path else "html"))
    if not tracks:
        rep.add("G10", WARN, "No CSS available to check margins.")
        return
    left_min = float(mg.get("print_left_mm_min", 24))
    left_max = float(mg.get("print_left_mm_max", 28))
    for tr, css, name in tracks:
        vals = _css_page_margins(css, tr if tr in ("print", "electronic") else None)
        if not vals:
            rep.add("G10", WARN, f"Could not read @page margins for {tr} track.", name)
            continue
        desc = ", ".join(f"{k} {v:.1f}mm" for k, v in vals.items())
        if tr == "print":
            if not (left_min - 0.01 <= vals["left"] <= left_max + 0.01):
                rep.add("G10", FAIL, f"Print track left binding margin {vals['left']:.1f} mm outside {left_min}-{left_max} mm ({desc}).", name)
            if vals["left"] <= vals["right"]:
                rep.add("G10", FAIL, f"Print track left margin must exceed right margin for binding ({desc}).", name)
        elif tr == "electronic":
            if len({round(v, 2) for v in vals.values()}) != 1:
                rep.add("G10", FAIL, f"Electronic track margins must be symmetric with zero binding bleed ({desc}).", name)
        else:
            rep.note("G10", f"Track not declared for {name}; margins: {desc}.")
        rep.note("G10", f"{tr}: {desc}")
    hint = _pdf_margin_hint(ctx)
    if hint:
        for line in hint.splitlines():
            if "Page size" in line:
                rep.note("G10", "PDF " + norm_ws(line))


def gate11(ctx: Ctx, rep: Report):
    a = ctx.get("attestations.visual_contact_sheet", {}) or {}
    if not truthy(a.get("checked")):
        rep.add("G11", MANUAL, "Visual contact-sheet eye-check of every modified page not attested.")
        return
    if not a.get("reviewer"):
        rep.add("G11", WARN, "Contact-sheet check attested without reviewer.")
    modified = set(str(x) for x in as_list(a.get("modified_pages")))
    checked = set(str(x) for x in as_list(a.get("pages_checked")))
    missing = sorted(modified - checked)
    if missing:
        rep.add("G11", FAIL, f"Modified pages not eye-checked: {', '.join(missing)}")
    rep.note("G11", f"Reviewer: {a.get('reviewer', '-')}; pages checked: {len(checked)}.")


def gate12(ctx: Ctx, rep: Report):
    a = ctx.get("attestations.physical_page1_test_print", {}) or {}
    if not truthy(a.get("signed_off")):
        rep.add("G12", MANUAL, "Physical Page-1 test print not signed off.")
        return
    for k in ("printer", "date"):
        if not a.get(k):
            rep.add("G12", WARN, f"Test print sign-off missing '{k}'.")
    if not truthy(ctx.get("print.cover_edge_confirmed")):
        rep.add("G12", FAIL, "Cover edge geometry / printer capability (borderless vs office A4) not confirmed by physical test print.")
    rep.note("G12", f"Printer: {a.get('printer', '-')}; date: {a.get('date', '-')}.")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Zero-defect preflight QA for B2B tender packages (12 gates + pipeline gates).",
        epilog="Exit codes: 0 pass, 1 hard failure, 2 usage/manifest error.")
    ap.add_argument("--manifest", "-m", required=True, help="Bid manifest (.yaml/.yml/.json)")
    ap.add_argument("--report-dir", "-o", default=None, help="Directory for preflight_report.json/.md (default: alongside manifest)")
    ap.add_argument("--ocr", choices=["auto", "on", "off"], default="auto", help="OCR scan of images: auto = use tesseract if installed (default)")
    ap.add_argument("--strict", action="store_true", help="Treat warnings as failures")
    ap.add_argument("--quiet", "-q", action="store_true", help="Do not print the Markdown report")
    ap.add_argument("--version", action="version", version=VERSION)
    args = ap.parse_args(argv)

    mp = Path(args.manifest)
    if not mp.exists():
        print(f"error: manifest not found: {mp}", file=sys.stderr)
        return 2
    try:
        m = load_manifest(mp)
    except Exception as e:
        print(f"error: cannot parse manifest {mp}: {e}", file=sys.stderr)
        return 2

    ctx = Ctx(mp, m, args)
    rep = Report()
    if ctx.get("inputs.html") and not (ctx.html_path and ctx.html_path.exists()):
        rep.add("G1", FAIL, f"Declared HTML input not found: {ctx.get('inputs.html')}")
    if ctx.get("inputs.pdf") and not (ctx.pdf_path and ctx.pdf_path.exists()):
        rep.add("G1", FAIL, f"Declared PDF input not found: {ctx.get('inputs.pdf')}")
    if ctx.pdf_path and ctx.pdf_path.exists() and not shutil.which("pdftotext"):
        rep.add("G2", WARN, "PDF supplied but pdftotext is not installed; PDF text checks limited.")

    for fn in (gate_m0, gate_signoffs, gate_finance, gate1, gate2, gate3, gate4, gate5, gate6, gate7, gate8, gate9, gate10, gate11, gate12):
        try:
            fn(ctx, rep)
        except Exception as e:  # keep other gates running
            gate = {"gate_m0": "M0", "gate_signoffs": "S", "gate_finance": "F"}.get(fn.__name__, fn.__name__.replace("gate", "G"))
            rep.add(gate, FAIL, f"Gate crashed: {type(e).__name__}: {e}")

    result = rep.to_dict(mp, args.strict)
    out_dir = Path(args.report_dir) if args.report_dir else mp.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "preflight_report.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    md = render_markdown(result)
    (out_dir / "preflight_report.md").write_text(md, encoding="utf-8")
    if not args.quiet:
        print(md)
        print(f"Reports: {out_dir / 'preflight_report.json'}  {out_dir / 'preflight_report.md'}")
    return 1 if result["result"] == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
