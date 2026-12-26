#!/usr/bin/env python3
"""bidpro dual-track builder (reference implementation).

Prepares Print and Electronic versions of an HTML bid by injecting a track
stylesheet and track markers:

  print       left binding margin (default 26 mm, recommended 24-28 mm), other
              margins 18/16/18 mm; wet-ink signature slots left blank for the
              Original, EXCEPT historical corporate policy pages, which keep
              their original signature/seal on every version.
  electronic  symmetric margins (default 18 mm, zero binding bleed) for screen
              viewing; optional right-edge paging-seal overlay hook.

Stdlib only. Output is HTML; compile to PDF with your usual renderer.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

VERSION = "1.2.0"

STYLE_ID = "dual-track-style"
HOOK_ID = "paging-seal-overlay"


def print_css(binding: float, top: float, right: float, bottom: float, blank_wet_ink: bool) -> str:
    wet = ""
    if blank_wet_ink:
        wet = """
  /* Print Original: tender signature pages keep blank slots for wet-ink signing/sealing. */
  .signature-block[data-stamp="wet-ink-slot"] .signature-image,
  .signature-block[data-stamp="wet-ink-slot"] .seal-image,
  .signature-block[data-stamp="signed-sealed"] .signature-image,
  .signature-block[data-stamp="signed-sealed"] .seal-image { visibility: hidden; }
  .signature-block[data-stamp="wet-ink-slot"]::after { content: ""; }
  /* Exception: historical corporate policy pages keep their original signature/seal. */
  [data-doc-type="historical-policy"] .signature-block .signature-image,
  [data-doc-type="historical-policy"] .signature-block .seal-image,
  .signature-block[data-stamp="historical-identical"] .signature-image,
  .signature-block[data-stamp="historical-identical"] .seal-image { visibility: visible; }
"""
    return f"""
  /* dual-track: PRINT (binding margin on the left) */
  @page {{ size: A4; margin: {top:g}mm {right:g}mm {bottom:g}mm {binding:g}mm; }}
  html[data-track="print"] body {{ }}
  .paging-seal-overlay {{ display: none !important; }}
  .standalone-doc {{ break-before: page; break-after: page; }}
  .signature-block {{ break-inside: avoid; }}
{wet}"""


def electronic_css(margin: float, paging_seal: str | None) -> str:
    seal = ""
    if paging_seal:
        seal = f"""
  /* Paging-seal overlay hook: a translucent band on the right edge of every page. */
  .paging-seal-overlay {{
    position: fixed; right: 0; top: 40%; width: 8mm; height: 40mm;
    border: 0.4mm solid rgba(180, 0, 0, 0.55); color: rgba(180, 0, 0, 0.55);
    writing-mode: vertical-rl; text-align: center; font-size: 7pt; letter-spacing: 0.5mm;
  }}
"""
    else:
        seal = "  .paging-seal-overlay { display: none !important; }\n"
    return f"""
  /* dual-track: ELECTRONIC (symmetric, zero binding bleed) */
  @page {{ size: A4; margin: {margin:g}mm {margin:g}mm {margin:g}mm {margin:g}mm; }}
  .standalone-doc {{ break-before: page; break-after: page; }}
  .signature-block {{ break-inside: avoid; }}
  /* Electronic copies carry the authorized signature + company seal. */
  .signature-image, .seal-image {{ visibility: visible; }}
{seal}"""


def strip_previous(html: str) -> str:
    html = re.sub(rf'\s*<style id="{STYLE_ID}"[^>]*>.*?</style>', "", html, flags=re.S)
    html = re.sub(rf'\s*<div id="{HOOK_ID}"[^>]*>.*?</div>', "", html, flags=re.S)
    html = re.sub(r'\sdata-track="[^"]*"', "", html)
    html = re.sub(r'\sdata-wet-ink="[^"]*"', "", html)
    return html


def set_html_attrs(html: str, track: str, wet_ink: str | None) -> str:
    m = re.search(r"<html\b([^>]*)>", html, flags=re.I)
    attrs = f' data-track="{track}"' + (f' data-wet-ink="{wet_ink}"' if wet_ink else "")
    if not m:
        return f'<html{attrs}>\n' + html
    return html[:m.end() - 1] + attrs + html[m.end() - 1:]


def inject_style(html: str, css: str, track: str) -> str:
    block = f'\n<style id="{STYLE_ID}" data-track="{track}">{css}</style>\n'
    m = re.search(r"</head\s*>", html, flags=re.I)
    if m:
        return html[:m.start()] + block + html[m.start():]
    return block + html


def inject_hook(html: str, text: str) -> str:
    safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    hook = f'<div id="{HOOK_ID}" class="paging-seal-overlay" aria-hidden="true">{safe}</div>'
    m = re.search(r"<body\b[^>]*>", html, flags=re.I)
    if m:
        return html[:m.end()] + "\n" + hook + html[m.end():]
    return hook + html


def build(html: str, track: str, args) -> str:
    html = strip_previous(html)
    if track == "print":
        wet = "blank" if args.original else "signed"
        out = set_html_attrs(html, "print", wet)
        out = inject_style(out, print_css(args.binding_margin_mm, args.print_top_mm, args.print_right_mm,
                                          args.print_bottom_mm, args.original), "print")
    else:
        out = set_html_attrs(html, "electronic", None)
        out = inject_style(out, electronic_css(args.electronic_margin_mm, args.paging_seal), "electronic")
        if args.paging_seal:
            out = inject_hook(out, args.paging_seal)
    banner = (f"<!-- bidpro dual-track build: track={track}"
              f"{' original(wet-ink blank)' if track == 'print' and args.original else ''}. "
              "Generated file: edit the source, not this output. -->\n")
    return banner + out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Prepare Print and Electronic tracks of an HTML bid (dual-track reference builder).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("input", help="Source bid HTML")
    ap.add_argument("--mode", choices=["print", "electronic", "both"], default="both", help="Track(s) to generate")
    ap.add_argument("--out-dir", "-o", default=None, help="Output directory (default: alongside input)")
    ap.add_argument("--binding-margin-mm", type=float, default=26.0, help="Print track left binding margin (24-28 mm)")
    ap.add_argument("--print-top-mm", type=float, default=18.0, help="Print track top margin")
    ap.add_argument("--print-right-mm", type=float, default=16.0, help="Print track right margin")
    ap.add_argument("--print-bottom-mm", type=float, default=18.0, help="Print track bottom margin")
    ap.add_argument("--electronic-margin-mm", type=float, default=18.0, help="Electronic track symmetric margin")
    ap.add_argument("--copy", dest="original", action="store_false",
                    help="Print track is a COPY: keep signature/seal images instead of blank wet-ink slots")
    ap.add_argument("--paging-seal", default=None, metavar="TEXT",
                    help="Electronic track: add a right-edge paging-seal overlay hook with this text")
    ap.add_argument("--version", action="version", version=VERSION)
    args = ap.parse_args(argv)

    src = Path(args.input)
    if not src.exists():
        print(f"error: input not found: {src}", file=sys.stderr)
        return 2
    if not (24.0 <= args.binding_margin_mm <= 28.0):
        print(f"warning: binding margin {args.binding_margin_mm:g} mm is outside the recommended 24-28 mm", file=sys.stderr)
    html = src.read_text(encoding="utf-8")
    out_dir = Path(args.out_dir) if args.out_dir else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    tracks = ["print", "electronic"] if args.mode == "both" else [args.mode]
    for tr in tracks:
        suffix = "_print_original" if tr == "print" and args.original else ("_print_copy" if tr == "print" else "_electronic")
        dest = out_dir / f"{src.stem}{suffix}.html"
        dest.write_text(build(html, tr, args), encoding="utf-8")
        print(f"{tr}: {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
