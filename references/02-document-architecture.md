# 02 — Document Architecture & Visual/Print Engineering

Design for a human evaluator reading a physical bound binder.

## 1. Mandatory standalone-page rule

**One formal document, one dedicated page, signature/seal pinned to the bottom.** Never split across pages, never share a page with another document.

Applies to: Bid Letter, Power of Attorney, Quality / SLA / Delivery / Price / Payment / Integrity commitments, Deviation Tables, Financial Explanation Letters, Corporate Policy Statements (Quality / OHS / Environment).

Markup contract used by the preflight:

```html
<section class="standalone-doc" id="bid-letter" data-doc="Bid Letter" data-page="3"
         data-signature-date="2026-12-18">
  <h1>3. Bid Letter</h1>
  ...
  <div class="signature-block" data-pinned="bottom" data-stamp="wet-ink-slot">
    Authorized signature: ____________________  Company seal:
  </div>
</section>
```

CSS pattern:

```css
.standalone-doc { break-before: page; break-after: page; min-height: 240mm;
                  display: flex; flex-direction: column; }
.standalone-doc .signature-block { margin-top: auto; }   /* pins to bottom */
.signature-block { break-inside: avoid; }
```

Checks: each standalone document starts on its own page; content fits one page; signature block is the last element and pinned to the bottom; nothing follows it except page footer.

## 2. Attachment true-scale rule

| Attachment type | Examples | Rendering | Markup |
|---|---|---|---|
| A4 full-document originals | purchase orders, VAT/tax registration certificates, business licenses, distributor certificates, tax receipts | crop scan borders; **full-page**, crisp; portrait or landscape as the original | `data-attachment-kind="a4-document" data-render="full-page"` |
| Small physical IDs / booklets | passports, visas, work permits, ID cards | **natural 1:1 physical size, centered**; never stretched to A4 | `data-attachment-kind="physical-id" data-render="1:1" data-physical-width-mm="125" data-rendered-width-mm="125"` |

```css
.attachment-full img { width: 100%; height: auto; }
.attachment-id { display: flex; justify-content: center; align-items: center; }
.attachment-id img { width: 125mm; height: auto; }  /* physical width of the ID */
```

Scan guidance: 300 dpi, deskew, remove dark borders, keep stamps legible; check on the physical print, not only on screen.

### Portrait vs landscape orientation

Match the original document's physical orientation:

- **Landscape originals** (wide certificates, landscape tax forms, wide purchase orders, multi-column drawings or tables) go on a **dedicated landscape page** or are rotated cleanly by 90° to full-page width, so numbers, models and stamps stay readable. Never shrink a landscape document into a small strip on a portrait page.
- **Portrait originals** stay portrait and full-page.
- Small physical IDs/booklets are exempt: they are placed 1:1 and centered on a portrait page by design.

```html
<section class="page landscape-page" data-orientation="landscape">
  <figure class="attachment-full" data-attachment-kind="a4-document" data-render="full-page">…</figure>
</section>
```

```css
@page landscape { size: A4 landscape; }
.landscape-page { page: landscape; }
```

Gate 8 reads the real asset dimensions (image pixels, SVG `viewBox`, or `data-width`/`data-height`/`width`/`height`) and hard-fails when `width / height > 1.15` inside a portrait page without `class="landscape-page"`, `data-orientation="landscape"` or `data-rotated="90"`.

## 3. Four output modes, binding gutters & stamp rules

Since v1.3 the bid is produced in one of **four output modes** (`output.mode` in the manifest):

| Mode | Use case | Page geometry |
|---|---|---|
| `office-simplex` | self-printing, single-sided, office A4 printer | every page binds on the **left**: `@page { margin: 18mm 16mm 18mm <gutter>mm; }` |
| `office-duplex` | self-printing, double-sided, office A4 printer | mirrored gutter: odd pages (front) `@page :right { margin: 18mm 16mm 18mm <gutter>mm; }`, even pages (back) `@page :left { margin: 18mm <gutter>mm 18mm 16mm; }` |
| `print-shop` | commercial print shop / digital press | `@page { marks: crop cross; bleed: 3mm; }`; 300 DPI raster assets; CMYK-safe colors; cover spine width = (pages / 2 if duplex, else pages) × paper thickness |
| `electronic` | screen reading, USB or portal submission | symmetric `@page { margin: 18mm 18mm 18mm 18mm; }`; optional right-edge paging seal |

Office printers cannot print borderless: verify the non-printable boundary with a physical test print at T-12h.

### Binding method → gutter (`print.binding_method`)

| Binding | Gutter | Notes |
|---|---|---|
| `glue` (perfect / thermal glue) | 22–25 mm | recommended for formal bound tenders |
| `slide-bar` (clamp binder, default for office modes) | 24–28 mm | plus a 14 mm solid band on the cover's left spine matching the clamp width |
| `punched` (comb / wire-O / ring) | 26–30 mm | punch holes must never pierce text or table borders |

Loose-leaf is forbidden unless the RFP explicitly allows it (`print.allow_loose_leaf: true`).

### Stamp rules by version

| Aspect | Print Original | Print Copy | Electronic |
|---|---|---|

| Aspect | Print Original | Print Copy | Electronic |
|---|---|---|---|
| Margins | left binding margin 24–28 mm; others ~15–20 mm | same as Original | symmetric, zero binding bleed (e.g., 18 mm all sides) |
| Tender signature pages | blank slots for wet-ink signature/seal | authorized signature + company seal | authorized signature + company seal |
| Historical corporate documents | true historical effective date + original signature/seal | identical to Original | identical to Original |
| Paging seal (cross-page stamp on the right edge) | applied physically after binding | applied physically | optional overlay on the right edge |
| Viewing | paper | paper | screen |

**Historical corporate policy exception.** Pre-existing corporate documents (for example a Quality Policy effective 1 January) are not re-dated to the tender date and are not left blank on the Original: they carry their true effective date and the same signature/seal on Original and Copies. List each in the manifest:

```yaml
dates:
  tender_date: "2026-12-18"
  historical_policy_allowlist:
    - document: "Quality Policy"
      effective_date: "2026-01-01"
```

Generate outputs with:

```bash
python3 scripts/build_tracks.py bid.html --mode all --binding slide-bar --out-dir /tmp/tracks \
  --paging-seal "ACME INDUSTRIAL SERVICES"
python3 scripts/build_tracks.py bid.html --mode print-shop --page-count 120 --paper-thickness-mm 0.1 --duplex
```

The script injects a mode stylesheet, marks `<html data-mode="..." data-binding="...">`, blanks wet-ink slots on printed Originals (except historical policy pages), adds the slide-bar cover spine band, and adds an optional paging-seal overlay hook on the electronic output. `scripts/build_dual_track.py` remains as a backward-compatible wrapper (`--mode print` → `office-simplex`, `--mode both` → `office-simplex` + `electronic`, legacy file names).

### Cover edge discipline
- Confirm the physical printer's capability (borderless vs standard office A4 with non-printable edges) **before** final lock.
- Decide cover geometry: full-bleed cover needs borderless printing or trimming; otherwise keep a safe margin.
- Never guess bleed direction without a physical Page-1 test print. Record printer and result in `print.cover_edge_confirmed`.

## 4. Variable-injected templates (prevent stale dates and names)

Never hand-edit an old client's letter. Keep master templates with variables and render per tender:

```html
<header data-header-date="{{ tender_date }}">{{ tender_id }} · {{ client_name }}</header>
...
<p>Date: {{ tender_date }}</p>
```

Required variables: `tender_date`, `client_name`, `tender_id`. After rendering:
- no `{{ ... }}` remains;
- no previous client's name or tender ID remains (list them in `variables.stale_values`);
- header date = signature date = `tender_date` (except historical policies).

## 5. Three-way exact consistency

Cover declaration text, outer envelope/sealing-strip text, and the actual USB folder tree and filenames must match **character-for-character**.

Example declaration block (same text on cover and envelope):

```text
USB CONTENTS
01_Technical_Bid
02_Commercial_Bid
```

USB tree:

```text
01_Technical_Bid/
02_Commercial_Bid/
```

Pitfalls: full-width vs half-width characters, underscores vs spaces, trailing spaces, different ordering, renamed files after the cover was finalized. Generate all three from one source list.

## 6. Internal material isolation

Cost sheets, margin calculations, clarification strategy, negotiation elasticity, and internal critiques stay in an internal working folder. Delivery folders must contain no file or folder whose name starts with `internal_`. The preflight treats any such entry in the USB tree as a hard failure.

## 7. Numbering, TOC, and page references
- Number headings sequentially (1, 2, 3 …; 2.1, 2.2 …). No duplicates, no skips.
- Build the TOC from the compiled output's actual pages; re-check after every layout change.
- Page numbers in headers/footers must agree with the TOC.

## 8. Typography, color & signature discipline (v1.3)

- **One sans-serif stack per script** across the whole bid (for example `"Liberation Sans", Arial, sans-serif`). No mixing of serif, comic or unrelated families.
- **Light/regular body weight** (300–400); headings 500–600 for a restrained hierarchy. No all-bold walls of text.
- **Consistent body size** 9.5–10.5 pt and line-height 1.45–1.6. Keep section numbers and short labels on one line (`white-space: nowrap`).
- **Volume colors**: give each volume its own primary color (for example Technical = navy, Commercial = blue) and sync it across **four surfaces**: Cover, Running Header, Outer Envelope, Sealing Strip. Declare `visual.volume_colors` and `visual.volume_color_surfaces` in the manifest.
- **Signature/seal ink**: keep the legally expected ink color (for example blue wet ink); never apply `filter: grayscale` to signature or seal assets.
- **Bottom-pinned signatures**: `.standalone-doc { display: flex; flex-direction: column; }` and `.signature-block { margin-top: auto; break-inside: avoid; }`; nothing (text or spacer) follows the signature block except the page footer.
- **Clean wet-ink slots**: no placeholder hints such as "(Sign here)", "Wet-ink signature", "亲笔签名" or "签字处" inside `.signature-block`.
- **Real photos only**: use real operational photos, anonymize client nameplates, and never use generic stock photos. Mark photos with `data-photo="real"`.

## 9. Document freshness & validity (v1.3)

Expired certificates, stale registration extracts, outdated contact details or old price lists cause disqualification. Declare them in the manifest:

```yaml
assets_validity:
  - asset_id: "business-registration"
    name: "Business Registration Extract"
    issued_date: "2026-10-15"
    max_age_days: 180
  - asset_id: "representative-id"
    name: "Authorized Representative Identification"
    valid_until: "2031-05-09"
pricing:
  baseline_date: "2026-12-17"
  max_age_days: 90
deprecated_values:
  - "old-portal.example.invalid"
  - "Previous Client Ltd"
```

Gate 13 compares everything with `dates.tender_date`: expired `valid_until` → hard fail; expiring within 30 days → warning; older than `max_age_days` → hard fail (except historical corporate policies listed in `dates.historical_policy_allowlist`); any `deprecated_values` hit in the HTML/PDF → hard fail.
