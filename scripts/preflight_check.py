#!/usr/bin/env python3
"""bidpro preflight check.

Automated zero-defect QA for B2B tender packages. Reads a bid manifest (YAML or
JSON) and checks the bid HTML/PDF, USB delivery folder and envelope text against
the 14 preflight gates plus pipeline gates (Day-0 alignment, domain sign-offs,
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

VERSION = "1.3.0"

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
    ("G8", "Attachment true-scale, orientation & portrait/landscape match"),
    ("G9", "Cloud/local sync hygiene"),
    ("G10", "Output mode & binding method margins/gutters"),
    ("G11", "Visual contact-sheet eye-check"),
    ("G12", "Physical Page-1 test print sign-off"),
    ("G13", "Document freshness, expiration & deprecated values"),
    ("G14", "Typography, color discipline & signature bottom-pinning"),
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
    gate8_orientation(ctx, rep)


# ---- Gate 8 (v1.3): landscape originals must not be squeezed into portrait pages ----
LANDSCAPE_RATIO = 1.15


def _num(v):
    if v is None:
        return None
    m = re.match(r"^\s*([\d.]+)\s*(px|mm|cm|in|pt|%)?\s*$", str(v))
    if not m or m.group(2) == "%":
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _raster_size(path: Path):
    """Return (width, height) in pixels for PNG/GIF/JPEG/BMP/WebP, or None."""
    try:
        d = path.read_bytes()
    except OSError:
        return None
    try:
        if d.startswith(b"\x89PNG") and len(d) >= 24:
            return struct.unpack(">II", d[16:24])
        if d[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", d[6:10])
        if d.startswith(b"BM") and len(d) >= 26:
            w, h = struct.unpack("<ii", d[18:26])
            return abs(w), abs(h)
        if d[:4] == b"RIFF" and d[8:12] == b"WEBP":
            cc = d[12:16]
            if cc == b"VP8X":
                w = int.from_bytes(d[24:27], "little") + 1
                h = int.from_bytes(d[27:30], "little") + 1
                return w, h
            if cc == b"VP8 ":
                w, h = struct.unpack("<HH", d[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if cc == b"VP8L":
                b = int.from_bytes(d[21:25], "little")
                return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
        if d.startswith(b"\xff\xd8"):
            pos = 2
            while pos + 9 < len(d):
                if d[pos] != 0xFF:
                    pos += 1
                    continue
                marker = d[pos + 1]
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                    pos += 2 if marker != 0xFF else 1
                    continue
                ln = struct.unpack(">H", d[pos + 2:pos + 4])[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", d[pos + 5:pos + 9])
                    return w, h
                pos += 2 + ln
    except Exception:
        return None
    return None


def _svg_size(svg: Node):
    vb = svg.attrs.get("viewbox")
    if vb:
        parts = re.split(r"[\s,]+", vb.strip())
        if len(parts) == 4:
            w, h = _num(parts[2]), _num(parts[3])
            if w and h:
                return w, h
    w, h = _num(svg.attrs.get("width")), _num(svg.attrs.get("height"))
    if w and h:
        return w, h
    return None


def _media_size(media: Node, base: Path):
    """Actual dimensions of an <img>/<svg>/<object> attachment asset."""
    w = _num(media.attrs.get("data-width"))
    h = _num(media.attrs.get("data-height"))
    if w and h:
        return w, h, "data-width/data-height"
    if media.tag == "svg":
        sz = _svg_size(media)
        if sz:
            return sz[0], sz[1], "svg"
    src = media.attrs.get("src") or media.attrs.get("data") or ""
    if src and not src.startswith("data:"):
        fp = Path(src) if Path(src).is_absolute() else base / src
        if fp.suffix.lower() == ".svg" and fp.exists():
            try:
                root, _ = parse_html(fp)
                for n in root.iter():
                    if n.tag == "svg":
                        sz = _svg_size(n)
                        if sz:
                            return sz[0], sz[1], fp.name
            except Exception:
                pass
        elif fp.exists():
            sz = _raster_size(fp)
            if sz:
                return sz[0], sz[1], fp.name
    w, h = _num(media.attrs.get("width")), _num(media.attrs.get("height"))
    if w and h:
        return w, h, "width/height attributes"
    return None


def _attachment_size(n: Node, base: Path):
    w = _num(n.attrs.get("data-width"))
    h = _num(n.attrs.get("data-height"))
    if w and h:
        return w, h, "data-width/data-height"
    if n.tag in ("img", "svg", "object"):
        sz = _media_size(n, base)
        if sz:
            return sz
    for c in n.iter():
        if c.tag in ("img", "svg", "object", "embed"):
            sz = _media_size(c, base)
            if sz:
                return sz
    w, h = _num(n.attrs.get("width")), _num(n.attrs.get("height"))
    if w and h:
        return w, h, "width/height attributes"
    return None


def _is_landscape_marker(n: Node) -> bool:
    return ("landscape-page" in n.classes
            or (n.attrs.get("data-orientation") or "").lower() == "landscape"
            or (n.attrs.get("data-page-orientation") or "").lower() == "landscape")


def _is_rotated(n: Node) -> bool:
    for x in [n] + list(n.iter()):
        if str(x.attrs.get("data-rotated", "")).strip().rstrip("deg") in ("90", "-90", "270"):
            return True
        st = x.attrs.get("style", "")
        if re.search(r"rotate\(\s*-?(90|270)deg", st):
            return True
    return False


def gate8_orientation(ctx: Ctx, rep: Report):
    base = ctx.html_path.parent if ctx.html_path else ctx.base
    checked = 0
    unknown = 0
    for n in ctx.root.iter():
        kind = n.attrs.get("data-attachment-kind")
        is_media = n.tag in ("img", "svg") and not kind
        if not kind and not is_media:
            continue
        if kind in ("physical-id", "booklet"):
            # Small physical IDs/booklets are placed 1:1 centred on a portrait page by design.
            continue
        if "photo" in n.classes or n.attrs.get("data-photo") is not None:
            continue  # operational photos are not document attachments
        if not kind:
            # bare media: skip if it sits inside a declared attachment container or is a signature/seal asset
            anc = list(n.ancestors())
            if any(a.attrs.get("data-attachment-kind") for a in anc):
                continue
            cls = " ".join(" ".join(a.classes) for a in anc + [n]).lower()
            if any(k in cls for k in ("signature", "seal", "logo", "icon", "photo")):
                continue
        name = n.attrs.get("data-attachment-name") or n.attrs.get("alt") or n.attrs.get("id") or kind or n.tag
        sz = _attachment_size(n, base)
        if not sz:
            unknown += 1
            continue
        w, h, src = sz
        if h <= 0:
            continue
        checked += 1
        ratio = w / h
        chain = [n] + list(n.ancestors())
        landscape_ctx = any(_is_landscape_marker(x) for x in chain)
        if ratio > LANDSCAPE_RATIO and not landscape_ctx and not _is_rotated(n):
            rep.add("G8", FAIL,
                    f"Landscape original '{name}' ({w:g}x{h:g}, ratio {ratio:.2f} > {LANDSCAPE_RATIO}) is placed on a portrait page "
                    "without a landscape page (class='landscape-page' / data-orientation='landscape') or 90-degree rotation; "
                    "it would be shrunk into an unreadable strip.", src)
        elif ratio < 1 / LANDSCAPE_RATIO and landscape_ctx and (n.attrs.get("data-orientation") or "").lower() != "portrait":
            rep.note("G8", f"Portrait original '{name}' (ratio {ratio:.2f}) sits on a landscape page; verify this is intended.")
    rep.note("G8", f"Aspect ratio checked for {checked} attachment asset(s); {unknown} without readable dimensions.")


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


MODE_ALIASES = {
    "print": "office-simplex", "simplex": "office-simplex", "office-simplex": "office-simplex",
    "duplex": "office-duplex", "office-duplex": "office-duplex",
    "print-shop": "print-shop", "printshop": "print-shop", "commercial-print": "print-shop",
    "electronic": "electronic", "digital": "electronic",
}
BINDING_RANGES = {"glue": (22.0, 25.0), "slide-bar": (24.0, 28.0), "punched": (26.0, 30.0)}
BINDING_ALIASES = {
    "glue": "glue", "perfect": "glue", "perfect-binding": "glue", "thermal": "glue",
    "slide-bar": "slide-bar", "slidebar": "slide-bar", "slide_bar": "slide-bar", "clamp": "slide-bar",
    "punched": "punched", "punch": "punched", "comb": "punched", "wire-o": "punched", "ring": "punched",
    "loose-leaf": "loose-leaf", "looseleaf": "loose-leaf", "loose_leaf": "loose-leaf", "loose": "loose-leaf",
}


def _margin_from_body(body: str):
    m = re.search(r"(?<![-\w])margin\s*:\s*([^;]+)", body)
    if not m:
        vals = {}
        for side in ("top", "right", "bottom", "left"):
            mm = re.search(rf"margin-{side}\s*:\s*([^;]+)", body)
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


def _page_rules(css: str):
    """List of (selector, body) for @page rules in cascade order."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(norm_ws(sel).lower(), body) for sel, body in re.findall(r"@page([^{]*)\{([^}]*)\}", css, re.S)]


def _effective_page(css: str, pseudo: str | None):
    """Margins and declarations for @page or @page :left/:right, honouring cascade order."""
    rules = _page_rules(css)
    margins = None
    decls = ""
    for sel, body in rules:
        named = sel.replace(" ", "")
        if pseudo is None:
            applies = named == ""
        else:
            applies = named in ("", pseudo)
        if not applies:
            continue
        mg = _margin_from_body(body)
        if mg:
            margins = mg
        decls += ";" + body
    return margins, decls


def _desc(vals):
    return ", ".join(f"{k} {v:.1f}mm" for k, v in vals.items()) if vals else "n/a"


def _resolve_mode(ctx: Ctx, label: str | None):
    raw = label if label and label not in ("source",) else None
    if raw is None:
        raw = ctx.get("output.mode") or ctx.get("output.track")
    if raw is None:
        return None, None
    key = str(raw).strip().lower()
    return MODE_ALIASES.get(key), key


def gate10(ctx: Ctx, rep: Report):
    mg = ctx.get("margins", {}) or {}
    pr = ctx.get("print", {}) or {}
    tracks = []
    outs = ctx.get("output.tracks", {}) or {}
    if isinstance(outs, dict) and outs:
        for tr, path in outs.items():
            p = ctx.resolve(path)
            if p and p.exists():
                if p.suffix.lower() in (".html", ".htm"):
                    _, css = parse_html(p)
                    tracks.append((tr, css, p.name))
            else:
                rep.add("G10", FAIL, f"Declared {tr} output not found: {path}")
    if not tracks and ctx.css:
        tracks.append((None, ctx.css, ctx.html_path.name if ctx.html_path else "html"))
    if not tracks:
        rep.add("G10", WARN, "No CSS available to check margins.")
        return

    # binding method
    raw_binding = pr.get("binding_method")
    binding = None
    if raw_binding:
        binding = BINDING_ALIASES.get(str(raw_binding).strip().lower())
        if binding is None:
            rep.add("G10", FAIL, f"Unknown print.binding_method '{raw_binding}' (use glue, slide-bar or punched).")
    if binding == "loose-leaf":
        if truthy(pr.get("allow_loose_leaf")):
            rep.add("G10", WARN, "Loose-leaf binding declared and allowed by manifest; confirm the RFP permits loose-leaf.")
        else:
            rep.add("G10", FAIL, "Loose-leaf binding is not authorized (print.binding_method='loose-leaf' without print.allow_loose_leaf: true).")
        binding = None

    for label, css, name in tracks:
        mode, raw = _resolve_mode(ctx, label)
        if mode is None:
            if raw:
                rep.add("G10", FAIL, f"Unknown output mode '{raw}' (use office-simplex, office-duplex, print-shop or electronic).", name)
            else:
                rep.add("G10", WARN, f"No output.mode / output.track declared for {name}; margins not checked.", name)
            continue
        if raw in ("print",):
            rep.note("G10", f"Legacy track 'print' treated as 'office-simplex'.")
        b = binding
        if b is None and raw_binding is None and mode in ("office-simplex", "office-duplex"):
            b = "slide-bar"
            rep.note("G10", "print.binding_method not declared; default 'slide-bar' (24-28 mm) assumed for office mode.")
        if b:
            lo, hi = BINDING_RANGES[b]
        else:
            lo = float(mg.get("print_left_mm_min", 24)); hi = float(mg.get("print_left_mm_max", 28))
        rng = f"{lo:g}-{hi:g} mm" + (f" for {b} binding" if b else "")

        def check_gutter(val, side_desc):
            if val < lo - 0.01:
                rep.add("G10", FAIL, f"{mode}: {side_desc} binding gutter {val:.1f} mm is below the minimum {rng}.", name)
            elif val > hi + 0.01:
                rep.add("G10", FAIL, f"{mode}: {side_desc} binding gutter {val:.1f} mm exceeds the maximum {rng}.", name)

        if mode == "office-simplex":
            vals, _ = _effective_page(css, None)
            if not vals:
                rep.add("G10", FAIL, "office-simplex: no @page margin rule found.", name)
                continue
            check_gutter(vals["left"], "left")
            if vals["left"] <= vals["right"]:
                rep.add("G10", FAIL, f"office-simplex: left margin must exceed right margin for binding ({_desc(vals)}).", name)
            rep.note("G10", f"office-simplex: {_desc(vals)}; required gutter {rng}")
        elif mode == "office-duplex":
            sels = [sel.replace(" ", "") for sel, _ in _page_rules(css)]
            missing = [x for x in (":right", ":left") if not any(x in s_ for s_ in sels)]
            if missing:
                rep.add("G10", FAIL, "office-duplex: missing mirrored page rule(s) " +
                        ", ".join(f"'@page {x}'" for x in missing) +
                        "; odd pages need the gutter on the left and even pages on the right.", name)
                continue
            right_pg, _ = _effective_page(css, ":right")
            left_pg, _ = _effective_page(css, ":left")
            if not right_pg or not left_pg:
                rep.add("G10", FAIL, "office-duplex: could not read margins of @page :left / @page :right.", name)
                continue
            check_gutter(right_pg["left"], "odd-page left")
            check_gutter(left_pg["right"], "even-page right")
            if right_pg["left"] <= right_pg["right"]:
                rep.add("G10", FAIL, f"office-duplex: odd pages (@page :right) must have the wider margin on the LEFT ({_desc(right_pg)}).", name)
            if left_pg["right"] <= left_pg["left"]:
                rep.add("G10", FAIL, f"office-duplex: even pages (@page :left) must have the wider margin on the RIGHT ({_desc(left_pg)}).", name)
            if abs(right_pg["left"] - left_pg["right"]) > 0.01 or abs(right_pg["right"] - left_pg["left"]) > 0.01:
                rep.add("G10", FAIL, f"office-duplex: @page :left and @page :right margins are not mirrored "
                        f"(odd: {_desc(right_pg)}; even: {_desc(left_pg)}).", name)
            rep.note("G10", f"office-duplex: odd {_desc(right_pg)} | even {_desc(left_pg)}; required gutter {rng}")
        elif mode == "print-shop":
            _, decls = _effective_page(css, None)
            allcss = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
            bleed = re.search(r"bleed\s*:\s*([^;]+)", allcss)
            marks = re.search(r"marks\s*:\s*([^;]+)", allcss)
            if not bleed or (_len_mm(bleed.group(1)) or 0) < 2.99:
                rep.add("G10", FAIL, f"print-shop: '@page {{ bleed: 3mm }}' missing or below 3 mm (got {bleed.group(1).strip() if bleed else 'none'}).", name)
            if not marks or "crop" not in marks.group(1):
                rep.add("G10", FAIL, f"print-shop: crop marks missing ('@page {{ marks: crop cross }}'; got {marks.group(1).strip() if marks else 'none'}).", name)
            sp = re.search(r"--spine-width-mm\s*:\s*([\d.]+)", allcss)
            if sp:
                rep.note("G10", f"print-shop: cover spine width {sp.group(1)} mm")
            rep.note("G10", "print-shop: bleed " + (bleed.group(1).strip() if bleed else "none") +
                     "; marks " + (marks.group(1).strip() if marks else "none"))
        elif mode == "electronic":
            vals, _ = _effective_page(css, None)
            if not vals:
                rep.add("G10", WARN, "electronic: could not read @page margins.", name)
                continue
            if len({round(v, 2) for v in vals.values()}) != 1:
                rep.add("G10", FAIL, f"electronic: margins must be symmetric with zero binding offset ({_desc(vals)}).", name)
            rep.note("G10", f"electronic: {_desc(vals)}")

        if b == "slide-bar" and mode in ("office-simplex", "office-duplex"):
            if not re.search(r"cover-spine-band|\.cover::?before", css):
                rep.add("G10", WARN, f"{mode}: slide-bar binding expects a cover left spine visual band (e.g. 14 mm .cover-spine-band).", name)
            else:
                rep.note("G10", "slide-bar cover left spine band present.")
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
# Gate 13 - document freshness, expiration & deprecated values (v1.3)
# --------------------------------------------------------------------------
def _to_date(v):
    if v is None or v == "":
        return None
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    s_ = str(v).strip()[:10]
    try:
        return _dt.date.fromisoformat(s_)
    except ValueError:
        return None


def gate13(ctx: Ctx, rep: Report):
    tender = _to_date(ctx.get("dates.tender_date") or ctx.get("tender.tender_date"))
    if tender is None:
        rep.add("G13", FAIL, "dates.tender_date missing or unparseable; freshness cannot be verified.")
        return
    allow = {}
    for item in as_list(ctx.get("dates.historical_policy_allowlist")):
        if isinstance(item, dict):
            allow[norm_ws(str(item.get("document", ""))).lower()] = _to_date(item.get("effective_date"))

    assets = ctx.get("assets_validity")
    entries = []
    if isinstance(assets, dict):
        # mapping form: asset_id -> {...}; or a wrapper with 'assets' / 'pricing'
        if "assets" in assets or "pricing" in assets:
            entries += [a for a in as_list(assets.get("assets")) if isinstance(a, dict)]
            pr = assets.get("pricing")
            if isinstance(pr, dict):
                entries.append({"asset_id": "pricing", "name": pr.get("name", "Price-list baseline"),
                                "issued_date": pr.get("baseline_date"), "max_age_days": pr.get("max_age_days"),
                                "valid_until": pr.get("valid_until")})
        else:
            for k, v in assets.items():
                if isinstance(v, dict):
                    entries.append(dict(v, asset_id=v.get("asset_id", k)))
    else:
        entries += [a for a in as_list(assets) if isinstance(a, dict)]
    pricing = ctx.get("pricing")
    if isinstance(pricing, dict) and pricing.get("baseline_date"):
        entries.append({"asset_id": "pricing", "name": "Price-list baseline",
                        "issued_date": pricing.get("baseline_date"), "max_age_days": pricing.get("max_age_days"),
                        "valid_until": pricing.get("valid_until")})
    if not entries:
        rep.add("G13", WARN, "No assets_validity declared in manifest; certificate freshness/expiry not verified.")

    warn_days = int(ctx.get("validity_warning_days", 30) or 30)
    for a in entries:
        aid = str(a.get("asset_id") or a.get("name") or "?")
        nm = str(a.get("name") or aid)
        label = f"{nm} [{aid}]"
        issued = _to_date(a.get("issued_date", a.get("baseline_date")))
        until = _to_date(a.get("valid_until"))
        max_age = a.get("max_age_days")
        if a.get("issued_date") and issued is None:
            rep.add("G13", FAIL, f"{label}: issued_date '{a.get('issued_date')}' is not a valid date.")
        if a.get("valid_until") and until is None:
            rep.add("G13", FAIL, f"{label}: valid_until '{a.get('valid_until')}' is not a valid date.")
        if until is not None:
            delta = (until - tender).days
            if delta < 0:
                rep.add("G13", FAIL, f"{label}: expired before the tender date (valid_until {until} < tender date {tender}).")
            elif delta <= warn_days:
                rep.add("G13", WARN, f"{label}: expires {delta} day(s) after the tender date (valid_until {until}); may lapse during evaluation/award.")
        if max_age not in (None, ""):
            try:
                max_age = int(max_age)
            except (TypeError, ValueError):
                rep.add("G13", FAIL, f"{label}: max_age_days '{max_age}' is not an integer.")
                max_age = None
            if max_age is not None:
                if issued is None:
                    rep.add("G13", FAIL, f"{label}: max_age_days declared but issued_date missing.")
                else:
                    age = (tender - issued).days
                    hist = allow.get(norm_ws(nm).lower(), allow.get(norm_ws(aid).lower()))
                    if age > max_age:
                        if hist is not None and hist == issued:
                            rep.note("G13", f"{label}: historical corporate policy dated {issued} is allowlisted; age {age} days not treated as stale.")
                        else:
                            rep.add("G13", FAIL, f"{label}: stale document, issued {issued} is {age} days before the tender date {tender} (max_age_days {max_age}).")
                    elif age < 0:
                        rep.add("G13", WARN, f"{label}: issued_date {issued} is after the tender date {tender}.")
        if issued is None and until is None:
            rep.add("G13", WARN, f"{label}: neither issued_date nor valid_until declared.")
    rep.note("G13", f"{len(entries)} validity entrie(s) checked against tender date {tender}; {len(allow)} historical allowlist entrie(s).")

    # deprecated values
    dep = []
    for v in as_list(ctx.get("deprecated_values")):
        if isinstance(v, dict):
            val = v.get("value")
            if val:
                dep.append((str(val), str(v.get("reason", "") or v.get("type", ""))))
        elif v not in (None, ""):
            dep.append((str(v), ""))
    texts = []
    if ctx.html_path and ctx.html_path.exists():
        texts.append(("html", ctx.html_text))
    if ctx.pdf_full:
        texts.append(("pdf", ctx.pdf_full))
    for extra_key in ("inputs.envelope_text",):
        ep = ctx.resolve(ctx.get(extra_key))
        if ep and ep.exists():
            texts.append(("envelope", ep.read_text(encoding="utf-8", errors="replace")))
    hits = 0
    for val, reason in dep:
        needle = norm_ws(val).lower()
        digits = re.sub(r"\D", "", val)
        for where, txt in texts:
            hay = norm_ws(txt).lower()
            found = needle in hay
            if not found and len(digits) >= 7 and re.fullmatch(r"[\d\s()+\-.]+", val.strip()):
                found = digits in re.sub(r"\D", "", txt)
            if found:
                hits += 1
                rep.add("G13", FAIL, f"Deprecated value '{val}' found in {where} text" + (f" ({reason})" if reason else "") + ".", where)
    rep.note("G13", f"{len(dep)} deprecated value(s) scanned; {hits} hit(s).")


# --------------------------------------------------------------------------
# Gate 14 - typography, color discipline & signature bottom-pinning (v1.3)
# --------------------------------------------------------------------------
GENERIC_FONTS = {"sans-serif", "serif", "monospace", "cursive", "fantasy", "system-ui", "ui-sans-serif",
                 "ui-serif", "ui-monospace", "ui-rounded", "-apple-system", "blinkmacsystemfont", "inherit",
                 "initial", "emoji", "math", "fangsong"}
SERIF_FONTS = {"times", "times new roman", "georgia", "garamond", "palatino", "palatino linotype", "book antiqua",
               "cambria", "liberation serif", "noto serif", "noto serif sc", "noto serif thai", "dejavu serif",
               "free serif", "songti sc", "simsun", "stsong", "pt serif", "merriweather", "libre baskerville",
               "source serif pro", "playfair display", "baskerville", "didot", "constantia"}
COMIC_FONTS = {"comic sans ms", "comic sans", "comic neue", "papyrus", "brush script mt", "chalkduster", "cursive"}
MONO_FONTS = {"courier", "courier new", "consolas", "menlo", "monaco", "liberation mono", "dejavu sans mono",
              "noto sans mono", "monospace", "ui-monospace"}
TEXT_SELECTORS_SKIP = ("code", "pre", "kbd", "samp")


def _css_rules(css: str):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        sel = norm_ws(sel)
        if sel.startswith("@"):
            continue
        out.append((sel, body))
    return out


def _decls(body: str) -> dict:
    d = {}
    for part in body.split(";"):
        if ":" in part:
            k, _, v = part.partition(":")
            d[k.strip().lower()] = v.strip()
    return d


def _split_fonts(v: str):
    return [f.strip().strip("\"'").lower() for f in v.split(",") if f.strip()]


def _pt(v: str):
    m = re.match(r"^\s*([\d.]+)\s*(pt|px|mm|em|rem|%)?\s*$", v or "")
    if not m:
        return None
    x = float(m.group(1))
    u = m.group(2) or "px"
    return {"pt": x, "px": x * 0.75, "mm": x * 72 / 25.4}.get(u)


def _weight(v: str):
    v = (v or "").strip().lower()
    if v in ("bold", "bolder"):
        return 700
    if v in ("normal", "regular"):
        return 400
    if v in ("light", "lighter"):
        return 300
    try:
        return int(v)
    except ValueError:
        return None


def _selector_targets(sel: str):
    return [norm_ws(x) for x in sel.split(",")]


def _inline_styles(ctx: Ctx):
    out = []
    if ctx.root is None:
        return out
    for n in ctx.root.iter():
        st = n.attrs.get("style")
        if st:
            out.append((n, _decls(st)))
    return out


def _classes_for_selector(sel: str):
    return set(re.findall(r"\.([\w-]+)", sel))


def gate14(ctx: Ctx, rep: Report):
    if ctx.root is None:
        rep.add("G14", WARN, "No HTML source; typography and signature pinning must be checked on the contact sheet.")
        return
    rules = _css_rules(ctx.css)
    inline = _inline_styles(ctx)

    # 1. Signature bottom-pinning on standalone documents
    css_all = re.sub(r"/\*.*?\*/", "", ctx.css, flags=re.S)
    flex_ok = {}
    for sel, body in rules:
        d = _decls(body)
        for s_ in _selector_targets(sel):
            if s_ in (".page", ".standalone-doc", "section.page", "section.standalone-doc", ".page.standalone-doc"):
                flex_ok.setdefault(s_, {}).update(d)
    def is_flex_col(d):
        return d.get("display", "").endswith("flex") and d.get("flex-direction", "row").startswith("column")
    container_flex = any(is_flex_col(d) for d in flex_ok.values())
    sig_auto = False
    for sel, body in rules:
        d = _decls(body)
        if "signature-block" in sel and (d.get("margin-top") == "auto" or d.get("margin", "").split()[:1] == ["auto"]):
            sig_auto = True
    standalone = [n for n in ctx.root.iter() if "standalone-doc" in n.classes]
    for n in standalone:
        name = n.attrs.get("data-doc") or n.attrs.get("id") or "standalone"
        st = _decls(n.attrs.get("style", ""))
        node_flex = is_flex_col(st) if st.get("display") else container_flex
        if not node_flex:
            rep.add("G14", FAIL, f"Standalone document '{name}' is not a flex column container (display: flex; flex-direction: column), so the signature cannot be pinned to the bottom.")
        sigs = [c for c in n.iter() if "signature-block" in c.classes]
        for s_ in sigs:
            sst = _decls(s_.attrs.get("style", ""))
            if not (sig_auto or sst.get("margin-top") == "auto"):
                rep.add("G14", FAIL, f"Signature block on '{name}' lacks 'margin-top: auto' bottom pinning.")
            if s_.attrs.get("data-pinned") != "bottom":
                rep.add("G14", FAIL, f"Signature block on '{name}' is not marked data-pinned='bottom'.")
            # trailing content after the signature block, anywhere up to the standalone container
            trailing = []
            node = s_
            while node is not None and node is not n.parent:
                parent = node.parent
                seen = False
                for c in parent.children:
                    if c is node:
                        seen = True
                        continue
                    if not seen:
                        continue
                    if isinstance(c, str):
                        if c.strip():
                            trailing.append(f"text '{norm_ws(c)[:40]}'")
                    elif "page-footer" not in c.classes and c.tag not in ("style", "script"):
                        trailing.append(f"<{c.tag}" + (f" class='{' '.join(sorted(c.classes))}'" if c.classes else "") + ">")
                if parent is n:
                    break
                node = parent
            if trailing:
                rep.add("G14", FAIL, f"Content follows the signature block on '{name}': {', '.join(trailing)}; the signature must be the last content at the bottom of the page.")
            hint = norm_ws(s_.text()).lower()
            for h in ("(sign here)", "sign here", "signature here", "(signature)", "wet-ink signature", "wet ink signature",
                          "signature slot", "sign & seal here", "亲笔签名", "在此签名", "签字处", "签名处", "盖章处"):
                if h in hint:
                    rep.add("G14", FAIL, f"Placeholder hint '{h}' inside the signature slot on '{name}'; wet-ink slots must be clean.")
                    break
    rep.note("G14", f"{len(standalone)} standalone document(s) checked for bottom-pinned signatures.")

    # 2. Font stacks: one sans-serif stack per script, no random mixing
    stacks = []
    for sel, body in rules:
        d = _decls(body)
        if "font-family" in d and not any(t in sel.lower() for t in TEXT_SELECTORS_SKIP):
            stacks.append((sel, d["font-family"]))
        if "font" in d and not any(t in sel.lower() for t in TEXT_SELECTORS_SKIP):
            m = re.search(r"\d[\d.]*\w*(?:/[\d.]+\w*)?\s+(.+)$", d["font"])
            if m:
                stacks.append((sel, m.group(1)))
    for n, d in inline:
        if "font-family" in d and n.tag not in TEXT_SELECTORS_SKIP:
            stacks.append((f"<{n.tag} style>", d["font-family"]))
    for n in ctx.root.iter():
        if n.tag == "font" and n.attrs.get("face"):
            stacks.append(("<font face>", n.attrs["face"]))
    primaries = {}
    for sel, fam in stacks:
        fl = _split_fonts(fam)
        if not fl:
            continue
        bad = [f for f in fl if f in SERIF_FONTS or f in COMIC_FONTS or f == "serif" or f == "cursive" or f == "fantasy"]
        # 'serif' generic fallback is acceptable only if a sans family precedes it? No: forbid serif families outright.
        if bad:
            rep.add("G14", FAIL, f"Non-sans-serif font {bad} in '{sel}' (font-family: {fam}); use one clean sans-serif stack.")
        primary = next((f for f in fl if f not in GENERIC_FONTS), fl[0])
        if primary in MONO_FONTS:
            continue
        primaries.setdefault(primary, set()).add(sel)
    if len(primaries) > 1:
        rep.add("G14", FAIL, "Mixed font families across the bid: " +
                "; ".join(f"'{k}' ({', '.join(sorted(v))})" for k, v in primaries.items()) +
                ". Lock one sans-serif stack per script.")
    if not stacks:
        rep.note("G14", "No explicit font-family declared; renderer default applies.")
    else:
        rep.note("G14", f"Primary font families: {', '.join(sorted(primaries)) or '-'}.")

    # 3. Body weight, size, line-height
    body_sels = {"body", "p", "li", "td", "th", "p, li, td, th", "html"}
    sizes, lhs = {}, {}
    for sel, body in rules:
        d = _decls(body)
        targets = _selector_targets(sel)
        is_body_text = any(t in body_sels or t in ("p, li", "td, th", "li, td, th") for t in targets)
        is_heading = any(re.fullmatch(r"h[1-6](\s*,\s*h[1-6])*", t) for t in targets)
        if "font-weight" in d:
            w = _weight(d["font-weight"])
            if w is not None and w >= 700:
                if is_body_text or sel.strip() in ("*", "body *"):
                    rep.add("G14", FAIL, f"Heavy bold body text: '{sel}' sets font-weight {d['font-weight']}; body text should be light/regular (300-400).")
                elif not is_heading and any(t in ("div", "section", "table", "main", ".content", ".page") for t in targets):
                    rep.add("G14", FAIL, f"Large block '{sel}' set to font-weight {d['font-weight']}; avoid all-bold walls of text.")
            elif w is not None and w < 300 and is_body_text:
                rep.add("G14", WARN, f"'{sel}' font-weight {w} is thinner than light (300).")
        if is_body_text:
            if "font-size" in d:
                v = _pt(d["font-size"])
                if v is not None:
                    sizes[sel] = v
            if "line-height" in d:
                try:
                    lhs[sel] = float(d["line-height"])
                except ValueError:
                    pass
    for n, d in inline:
        if n.tag in ("p", "li", "td", "th", "body", "div", "section") and "font-weight" in d:
            w = _weight(d["font-weight"])
            if w is not None and w >= 700 and len(norm_ws(n.text())) > 80:
                rep.add("G14", FAIL, f"Inline heavy bold (font-weight {d['font-weight']}) on a large <{n.tag}> text block.")
    for sel, v in sizes.items():
        if not (9.5 - 0.01 <= v <= 10.5 + 0.01):
            rep.add("G14", FAIL, f"Body text size {v:.2f}pt in '{sel}' outside 9.5-10.5pt.")
    for sel, v in lhs.items():
        if not (1.45 - 0.001 <= v <= 1.6 + 0.001):
            rep.add("G14", FAIL, f"Body line-height {v:g} in '{sel}' outside 1.45-1.6.")
    bold_tags = [n.tag for n in ctx.root.iter() if n.tag in ("b", "strong")]
    if len(bold_tags) > 12:
        rep.add("G14", WARN, f"{len(bold_tags)} <b>/<strong> elements; check for all-bold walls of text.")
    rep.note("G14", "Body sizes (pt): " + (", ".join(f"{k}={v:.2f}" for k, v in sizes.items()) or "default") +
             "; line-heights: " + (", ".join(f"{k}={v:g}" for k, v in lhs.items()) or "default"))

    # 4. Signature / seal must not be auto-grayscaled
    def is_sig_sel(sel):
        s_ = sel.lower()
        return any(k in s_ for k in ("signature", "seal", "stamp", "chop"))
    for sel, body in rules:
        d = _decls(body)
        f = (d.get("filter", "") + " " + d.get("-webkit-filter", "")).lower()
        if "grayscale" in f and not re.search(r"grayscale\(\s*0(%|\.0+)?\s*\)", f):
            if is_sig_sel(sel) or sel.strip() in ("img", "body", "*", "html", "body img", ".page img"):
                rep.add("G14", FAIL, f"Signature/seal assets auto-grayscaled: '{sel}' sets filter: {d.get('filter') or d.get('-webkit-filter')}.")
    for n, d in inline:
        f = (d.get("filter", "") + " " + d.get("-webkit-filter", "")).lower()
        if "grayscale" in f:
            cls = " ".join(n.classes).lower() + " " + (n.attrs.get("alt", "") + " " + n.attrs.get("src", "")).lower()
            anc = " ".join(" ".join(a.classes) for a in n.ancestors()).lower()
            if any(k in cls + " " + anc for k in ("signature", "seal", "stamp")):
                rep.add("G14", FAIL, f"Signature/seal asset <{n.tag}> auto-grayscaled by inline filter.")
    for n in ctx.root.iter():
        if n.tag in ("img", "svg", "image") and str(n.attrs.get("data-grayscale", "")).lower() in ("true", "1", "yes"):
            anc = " ".join(" ".join(a.classes) for a in n.ancestors()).lower()
            if "signature" in anc or "seal" in " ".join(n.classes).lower():
                rep.add("G14", FAIL, "Signature/seal asset marked data-grayscale.")

    # 5. Volume brand colors
    vc = ctx.get("visual.volume_colors")
    if isinstance(vc, dict) and vc:
        low_html = (ctx.html_path.read_text(encoding="utf-8", errors="replace").lower() if ctx.html_path else "")
        colors = {}
        for vol, col in vc.items():
            c = str(col).strip().lower()
            colors.setdefault(c, []).append(str(vol))
            if c and c not in low_html:
                rep.add("G14", WARN, f"Volume color {col} for '{vol}' not found in the bid HTML/CSS.")
        for c, vols in colors.items():
            if len(vols) > 1:
                rep.add("G14", FAIL, f"Volumes {vols} share the same brand color {c}; each volume needs a distinct primary color.")
        used = set()
        for n in ctx.root.iter():
            if n.attrs.get("data-volume"):
                used.add(n.attrs["data-volume"].strip().lower())
        undeclared = sorted(v for v in used if v not in {str(k).lower() for k in vc})
        if undeclared:
            rep.add("G14", WARN, f"Volumes used in HTML without a visual.volume_colors entry: {undeclared}")
        rep.note("G14", f"{len(vc)} volume color(s) declared: " + ", ".join(f"{k}={v}" for k, v in vc.items()))
    else:
        rep.note("G14", "No visual.volume_colors declared; volume color discipline not checked.")

    # 6. Four-place volume color sync: Cover, Running Header, Outer Envelope, Sealing Strip
    sync = ctx.get("visual.volume_color_surfaces")
    if isinstance(sync, dict) and sync:
        groups = {}
        for surf, col in sync.items():
            if isinstance(col, dict):
                for k, v in col.items():
                    groups.setdefault(str(surf).lower(), {})[norm_ws(str(k)).lower().replace("-", "_")] = str(v).strip().lower()
            else:
                groups.setdefault("_bid", {})[norm_ws(str(surf)).lower().replace("-", "_")] = str(col).strip().lower()
        alias = {"header": "running_header", "envelope": "outer_envelope", "strip": "sealing_strip", "seal_strip": "sealing_strip"}
        required = ("cover", "running_header", "outer_envelope", "sealing_strip")
        vc_low = {str(k).lower(): str(v).strip().lower() for k, v in (vc.items() if isinstance(vc, dict) else [])}
        for vol, surf in groups.items():
            surf = {alias.get(k, k): v for k, v in surf.items()}
            missing = [x for x in required if x not in surf]
            if missing:
                rep.add("G14", FAIL, f"Volume color sync for '{vol}' missing surface(s): {', '.join(missing)} (need cover, running_header, outer_envelope, sealing_strip).")
            vals = {surf[x] for x in required if x in surf}
            if len(vals) > 1:
                rep.add("G14", FAIL, f"Volume color not synced across the four surfaces for '{vol}': " +
                        ", ".join(f"{x}={surf[x]}" for x in required if x in surf))
            expected = vc_low.get(vol)
            if expected and vals and vals != {expected}:
                rep.add("G14", FAIL, f"Volume '{vol}' surfaces use {sorted(vals)} but visual.volume_colors declares {expected}.")
            if not missing and len(vals) == 1:
                rep.note("G14", f"Volume color synced across cover, running header, outer envelope and sealing strip for '{vol}': {vals.pop()}.")
    elif isinstance(vc, dict) and vc:
        rep.add("G14", WARN, "visual.volume_color_surfaces not declared; four-place volume color sync (cover, running header, outer envelope, sealing strip) not verified.")

    # 7. Real-photo rule
    photos = [n for n in ctx.root.iter() if n.attrs.get("data-photo") is not None or "photo" in n.classes]
    for n in photos:
        kind = (n.attrs.get("data-photo") or "").strip().lower()
        nm = n.attrs.get("data-photo-name") or n.attrs.get("alt") or n.attrs.get("id") or "photo"
        if kind in ("stock", "generic", "generic-stock", "ai-generated", "illustration"):
            rep.add("G14", FAIL, f"Photo '{nm}' is marked '{kind}'; only real operational photos are allowed (anonymize client nameplates).")
        elif kind not in ("real", "operational", "real-operational"):
            rep.add("G14", WARN, f"Photo '{nm}' has no data-photo='real' declaration; confirm it is a real operational photo.")
        if str(n.attrs.get("data-nameplate-anonymized", "true")).lower() in ("false", "no", "0"):
            rep.add("G14", FAIL, f"Photo '{nm}' shows a client nameplate that is not anonymized.")
    if photos:
        rep.note("G14", f"{len(photos)} photo(s) checked against the real-photo rule.")

# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Zero-defect preflight QA for B2B tender packages (14 gates + pipeline gates).",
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

    for fn in (gate_m0, gate_signoffs, gate_finance, gate1, gate2, gate3, gate4, gate5, gate6, gate7, gate8, gate9, gate10, gate11, gate12, gate13, gate14):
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
