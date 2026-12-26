#!/usr/bin/env python3
"""bidpro four-mode output builder (reference implementation, v1.3).

Prepares production versions of an HTML bid by injecting a mode stylesheet and
mode markers. Four output modes:

  office-simplex  self-printing, single-sided, office A4 printer:
                  every page binds on the LEFT -> @page margin left = gutter.
  office-duplex   self-printing, double-sided: mirrored gutter ->
                  @page :right (odd/front) gutter on the left,
                  @page :left  (even/back)  gutter on the right.
  print-shop      commercial print shop: 3 mm bleed on all edges, crop/cross
                  marks, optional cover spine width calculation.
  electronic      screen / USB / portal submission: symmetric margins, no
                  binding offset, optional right-edge paging-seal overlay.

Binding method -> binding gutter (mm):
  glue       22-25   perfect / thermal glue binding
  slide-bar  24-28   slide-bar / clamp binder (+ 14 mm cover left spine band)
  punched    26-30   comb / wire-O / punched binding

Legacy names are accepted: print -> office-simplex, both -> office-simplex +
electronic.

Stdlib only. Output is HTML; compile to PDF with your usual renderer.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

VERSION = "1.3.0"

STYLE_ID = "bidpro-track-style"
LEGACY_STYLE_ID = "dual-track-style"
HOOK_ID = "paging-seal-overlay"

MODES = ("office-simplex", "office-duplex", "print-shop", "electronic")
LEGACY_MODES = {"print": ["office-simplex"], "both": ["office-simplex", "electronic"]}

BINDING_RANGES = {
    "glue": (22.0, 25.0),
    "slide-bar": (24.0, 28.0),
    "punched": (26.0, 30.0),
}
BINDING_DEFAULT_GUTTER = {"glue": 24.0, "slide-bar": 26.0, "punched": 28.0}
SPINE_BAND_MM = 14.0


def _f(x: float) -> str:
    return f"{x:g}"


def wet_ink_css(blank_wet_ink: bool) -> str:
    if not blank_wet_ink:
        return """
  /* Copy: tender signature pages carry the authorized signature + company seal. */
  .signature-image, .seal-image { visibility: visible; }
"""
    return """
  /* Original: tender signature pages keep blank slots for wet-ink signing/sealing. */
  .signature-block[data-stamp="wet-ink-slot"] .signature-image,
  .signature-block[data-stamp="wet-ink-slot"] .seal-image,
  .signature-block[data-stamp="signed-sealed"] .signature-image,
  .signature-block[data-stamp="signed-sealed"] .seal-image { visibility: hidden; }
  /* Exception: historical corporate policy pages keep their original signature/seal. */
  [data-doc-type="historical-policy"] .signature-block .signature-image,
  [data-doc-type="historical-policy"] .signature-block .seal-image,
  .signature-block[data-stamp="historical-identical"] .signature-image,
  .signature-block[data-stamp="historical-identical"] .seal-image { visibility: visible; }
"""


LANDSCAPE_CSS = """
  /* Landscape originals (attachments wider than tall) get a dedicated landscape page. */
  @page landscape {{ size: A4 landscape; margin: {t}mm {r}mm {b}mm {l}mm; }}
  .landscape-page, [data-orientation="landscape"].page, section.landscape-page {{ page: landscape; }}
"""

COMMON_CSS = """
  .standalone-doc { break-before: page; break-after: page; }
  .signature-block { break-inside: avoid; }
"""


def spine_band_css(binding: str) -> str:
    if binding != "slide-bar":
        return ""
    return f"""
  /* slide-bar binding: {_f(SPINE_BAND_MM)} mm solid band on the cover's left spine, matched to the clamp width. */
  .cover {{ position: relative; }}
  .cover-spine-band, .cover::before {{
    content: ""; position: absolute; left: 0; top: 0; bottom: 0;
    width: {_f(SPINE_BAND_MM)}mm; background: var(--volume-color, #1f3a5f);
  }}
"""


def office_simplex_css(g: float, binding: str, top: float, right: float, bottom: float, blank: bool) -> str:
    return f"""
  /* bidpro mode: OFFICE-SIMPLEX (single-sided; binding gutter {_f(g)} mm on the LEFT of every page; binding={binding}) */
  @page {{ size: A4; margin: {_f(top)}mm {_f(right)}mm {_f(bottom)}mm {_f(g)}mm; }}
""" + LANDSCAPE_CSS.format(t=_f(top), r=_f(right), b=_f(bottom), l=_f(g)) + \
        "  .paging-seal-overlay { display: none !important; }\n" + COMMON_CSS + spine_band_css(binding) + wet_ink_css(blank)


def office_duplex_css(g: float, binding: str, top: float, right: float, bottom: float, blank: bool) -> str:
    return f"""
  /* bidpro mode: OFFICE-DUPLEX (double-sided; mirrored binding gutter {_f(g)} mm; binding={binding}) */
  @page {{ size: A4; margin: {_f(top)}mm {_f(right)}mm {_f(bottom)}mm {_f(g)}mm; }}
  /* Odd pages (front, :right): gutter on the LEFT. */
  @page :right {{ margin: {_f(top)}mm {_f(right)}mm {_f(bottom)}mm {_f(g)}mm; }}
  /* Even pages (back, :left): gutter on the RIGHT, so the back side is never swallowed by the binding. */
  @page :left {{ margin: {_f(top)}mm {_f(g)}mm {_f(bottom)}mm {_f(right)}mm; }}
""" + LANDSCAPE_CSS.format(t=_f(top), r=_f(right), b=_f(bottom), l=_f(g)) + \
        "  .paging-seal-overlay { display: none !important; }\n" + COMMON_CSS + spine_band_css(binding) + wet_ink_css(blank)


def spine_width_mm(page_count: int, thickness: float, duplex: bool) -> float:
    sheets = page_count / 2.0 if duplex else float(page_count)
    return sheets * thickness


def print_shop_css(blank: bool, spine: float | None, page_count, thickness, duplex: bool, margin: float) -> str:
    spine_note = ""
    root_var = ""
    if spine is not None:
        sheets = page_count / 2.0 if duplex else float(page_count)
        spine_note = (f"  /* print-shop cover spine width = {sheets:g} sheet(s) x {_f(thickness)} mm "
                      f"= {spine:.2f} mm ({'duplex' if duplex else 'simplex'}, {page_count} pages) */\n")
        root_var = f"  :root {{ --spine-width-mm: {spine:.2f}; --spine-width: {spine:.2f}mm; }}\n"
    elif page_count is None:
        spine_note = "  /* print-shop cover spine width: pass --page-count and --paper-thickness-mm to calculate */\n"
    return f"""
  /* bidpro mode: PRINT-SHOP (3 mm bleed on all four edges + crop/cross marks; 300 DPI raster assets; CMYK-safe colors) */
  @page {{ size: A4; margin: {_f(margin)}mm; bleed: 3mm; marks: crop cross; }}
""" + spine_note + root_var + \
        f"  @page landscape {{ size: A4 landscape; margin: {_f(margin)}mm; bleed: 3mm; marks: crop cross; }}\n" + \
        "  .landscape-page { page: landscape; }\n" + \
        "  .paging-seal-overlay { display: none !important; }\n" + COMMON_CSS + wet_ink_css(blank)


def electronic_css(margin: float, paging_seal: str | None) -> str:
    if paging_seal:
        seal = """
  /* Paging-seal overlay hook: a translucent band on the right edge of every page. */
  .paging-seal-overlay {
    position: fixed; right: 0; top: 40%; width: 8mm; height: 40mm;
    border: 0.4mm solid rgba(180, 0, 0, 0.55); color: rgba(180, 0, 0, 0.55);
    writing-mode: vertical-rl; text-align: center; font-size: 7pt; letter-spacing: 0.5mm;
  }
"""
    else:
        seal = "  .paging-seal-overlay { display: none !important; }\n"
    m = _f(margin)
    return f"""
  /* bidpro mode: ELECTRONIC (symmetric margins, zero binding offset) */
  @page {{ size: A4; margin: {m}mm {m}mm {m}mm {m}mm; }}
  @page landscape {{ size: A4 landscape; margin: {m}mm {m}mm {m}mm {m}mm; }}
  .landscape-page {{ page: landscape; }}
""" + COMMON_CSS + """  /* Electronic copies carry the authorized signature + company seal. */
  .signature-image, .seal-image { visibility: visible; }
""" + seal


def strip_previous(html: str) -> str:
    for sid in (STYLE_ID, LEGACY_STYLE_ID):
        html = re.sub(rf'\s*<style id="{sid}"[^>]*>.*?</style>', "", html, flags=re.S)
    html = re.sub(rf'\s*<div id="{HOOK_ID}"[^>]*>.*?</div>', "", html, flags=re.S)
    html = re.sub(r'\sdata-track="[^"]*"', "", html)
    html = re.sub(r'\sdata-mode="[^"]*"', "", html)
    html = re.sub(r'\sdata-binding="[^"]*"', "", html)
    html = re.sub(r'\sdata-wet-ink="[^"]*"', "", html)
    return html


def set_html_attrs(html: str, mode: str, binding: str | None, wet_ink: str | None) -> str:
    m = re.search(r"<html\b([^>]*)>", html, flags=re.I)
    attrs = f' data-track="{mode}" data-mode="{mode}"'
    if binding and mode in ("office-simplex", "office-duplex", "print-shop"):
        attrs += f' data-binding="{binding}"'
    if wet_ink:
        attrs += f' data-wet-ink="{wet_ink}"'
    if not m:
        return f"<html{attrs}>\n" + html
    return html[:m.end() - 1] + attrs + html[m.end() - 1:]


def inject_style(html: str, css: str, mode: str) -> str:
    block = f'\n<style id="{STYLE_ID}" data-track="{mode}" data-mode="{mode}">{css}</style>\n'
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


def resolve_modes(mode: str) -> list:
    if mode == "all":
        return list(MODES)
    if mode in LEGACY_MODES:
        return list(LEGACY_MODES[mode])
    return [mode]


def build(html: str, mode: str, args, gutter: float, spine: float | None) -> str:
    html = strip_previous(html)
    binding = args.binding
    blank = args.original and mode != "electronic"
    wet = None if mode == "electronic" else ("blank" if args.original else "signed")
    out = set_html_attrs(html, mode, binding, wet)
    if mode == "office-simplex":
        css = office_simplex_css(gutter, binding, args.top_mm, args.right_mm, args.bottom_mm, blank)
    elif mode == "office-duplex":
        css = office_duplex_css(gutter, binding, args.top_mm, args.right_mm, args.bottom_mm, blank)
    elif mode == "print-shop":
        css = print_shop_css(blank, spine, args.page_count, args.paper_thickness_mm, args.duplex, args.electronic_margin_mm)
    else:
        css = electronic_css(args.electronic_margin_mm, args.paging_seal)
    out = inject_style(out, css, mode)
    if mode == "electronic" and args.paging_seal:
        out = inject_hook(out, args.paging_seal)
    extra = ""
    if mode != "electronic":
        extra = " original(wet-ink blank)" if args.original else " copy(signed-sealed)"
    if mode in ("office-simplex", "office-duplex"):
        extra += f" binding={binding} gutter={_f(gutter)}mm"
    if mode == "print-shop" and spine is not None:
        extra += f" spine={spine:.2f}mm"
    banner = (f"<!-- bidpro build: mode={mode}{extra}. "
              "Generated file: edit the source, not this output. -->\n")
    return banner + out


def make_parser(prog_desc: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=prog_desc, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("input", help="Source bid HTML")
    ap.add_argument("--mode", choices=list(MODES) + ["all", "print", "both"], default="all",
                    help="Output mode(s); legacy: print = office-simplex, both = office-simplex + electronic")
    ap.add_argument("--out-dir", "-o", default=None, help="Output directory (default: alongside input)")
    ap.add_argument("--binding", choices=sorted(BINDING_RANGES) + ["loose-leaf"], default="slide-bar",
                    help="Binding method for office modes (loose-leaf is refused unless the RFP allows it)")
    ap.add_argument("--gutter-mm", type=float, default=None,
                    help="Binding gutter in mm (default: per binding method: glue 24, slide-bar 26, punched 28)")
    ap.add_argument("--binding-margin-mm", type=float, default=None,
                    help="Legacy alias of --gutter-mm")
    ap.add_argument("--top-mm", "--print-top-mm", dest="top_mm", type=float, default=18.0, help="Top margin")
    ap.add_argument("--right-mm", "--print-right-mm", dest="right_mm", type=float, default=16.0,
                    help="Outer (non-binding) side margin")
    ap.add_argument("--bottom-mm", "--print-bottom-mm", dest="bottom_mm", type=float, default=18.0, help="Bottom margin")
    ap.add_argument("--electronic-margin-mm", type=float, default=18.0,
                    help="Electronic (and print-shop content) symmetric margin")
    ap.add_argument("--copy", dest="original", action="store_false",
                    help="Printed output is a COPY: keep signature/seal images instead of blank wet-ink slots")
    ap.add_argument("--paging-seal", default=None, metavar="TEXT",
                    help="Electronic mode: add a right-edge paging-seal overlay hook with this text")
    ap.add_argument("--page-count", type=int, default=None, help="print-shop: total page count for spine calculation")
    ap.add_argument("--paper-thickness-mm", type=float, default=None,
                    help="print-shop: paper caliper per sheet in mm (e.g. 0.1 for 80 gsm)")
    ap.add_argument("--duplex", action="store_true", help="print-shop: pages are printed double-sided (sheets = pages / 2)")
    ap.add_argument("--allow-loose-leaf", action="store_true", help="Permit --binding loose-leaf (only if the RFP allows)")
    ap.add_argument("--legacy-names", action="store_true",
                    help="Write legacy file names (<stem>_print_original|_print_copy|_electronic.html)")
    ap.add_argument("--version", action="version", version=VERSION)
    return ap


def main(argv=None, legacy: bool = False) -> int:
    desc = ("Prepare the four output modes of an HTML bid: office-simplex, office-duplex, print-shop, electronic."
            if not legacy else
            "Backward-compatible wrapper: prepare Print and Electronic tracks of an HTML bid (see build_tracks.py).")
    ap = make_parser(desc)
    if legacy:
        ap.set_defaults(mode="both", legacy_names=True)
    args = ap.parse_args(argv)

    src = Path(args.input)
    if not src.exists():
        print(f"error: input not found: {src}", file=sys.stderr)
        return 2
    if args.binding == "loose-leaf" and not args.allow_loose_leaf:
        print("error: loose-leaf binding is not allowed unless the RFP permits it (pass --allow-loose-leaf)", file=sys.stderr)
        return 2

    gutter = args.gutter_mm if args.gutter_mm is not None else args.binding_margin_mm
    if gutter is None:
        gutter = BINDING_DEFAULT_GUTTER.get(args.binding, 26.0)
    if args.binding in BINDING_RANGES:
        lo, hi = BINDING_RANGES[args.binding]
        if not (lo <= gutter <= hi):
            print(f"warning: gutter {gutter:g} mm is outside the {args.binding} range {lo:g}-{hi:g} mm", file=sys.stderr)

    spine = None
    if args.page_count is not None and args.paper_thickness_mm is not None:
        if args.page_count <= 0 or args.paper_thickness_mm <= 0:
            print("error: --page-count and --paper-thickness-mm must be positive", file=sys.stderr)
            return 2
        spine = spine_width_mm(args.page_count, args.paper_thickness_mm, args.duplex)

    html = src.read_text(encoding="utf-8")
    out_dir = Path(args.out_dir) if args.out_dir else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    for mode in resolve_modes(args.mode):
        if args.legacy_names and mode == "office-simplex":
            suffix = "_print_original" if args.original else "_print_copy"
        elif args.legacy_names and mode == "electronic":
            suffix = "_electronic"
        else:
            suffix = f"_{mode}"
            if mode != "electronic" and not args.original:
                suffix += "_copy"
        dest = out_dir / f"{src.stem}{suffix}.html"
        dest.write_text(build(html, mode, args, gutter, spine), encoding="utf-8")
        msg = f"{mode}: {dest}"
        if mode == "print-shop" and spine is not None:
            msg += f"  (cover spine width {spine:.2f} mm)"
        print(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
