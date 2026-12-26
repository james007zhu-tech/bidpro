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

## 3. Dual-track Print vs Electronic specification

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

Generate tracks with:

```bash
python3 scripts/build_dual_track.py bid.html --mode both --out-dir /tmp/tracks \
  --binding-margin-mm 26 --paging-seal "ACME INDUSTRIAL SERVICES"
```

The script injects a track stylesheet, marks `<html data-track="print|electronic">`, blanks wet-ink slots on the print track (except historical policy pages), and adds an optional paging-seal overlay hook on the electronic track.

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
