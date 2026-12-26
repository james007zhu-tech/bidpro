---
name: bidpro
description: Use when preparing, reviewing, compiling, printing, or submitting a B2B industrial or enterprise tender/bid (RFP, RFQ, invitation to bid), or when building a bid strategy, bid document layout, print-vs-electronic versions, USB/envelope delivery pack, or pre-submission QA. Runs a Day-0 human alignment gate, strategic alignment to the buyer's evaluation, print-grade document engineering, and a backward-scheduled zero-defect delivery pipeline with a 14-gate preflight. Portable Agent Skill for Grok Bot, Claude Code, Codex, and Gemini.
license: MIT
metadata:
  version: "1.3"
  language: en
---

# bidpro — Zero-Defect B2B Tender System

Turns tendering from last-minute document assembly into a repeatable, strategy-driven, print-verified competitive advantage:

1. **Strategic winning** — connect bid architecture, pricing, technical proof, and value-adds to the buyer's evaluation rubric, approval chain, and competitor weaknesses.
2. **Zero-defect delivery** — hard time gates, a single merge lock, automated preflight, four output modes (office simplex/duplex, print shop, electronic), and physical test prints, so a contract is never lost to formatting, tax wording, or deadline slippage.

**Core premise (Module 0):** pricing is math; **tendering is a high-stakes human-organization trust and compliance ritual.** Design for a human evaluator flipping a physical bound binder under time pressure, not for a model reading HTML on a screen.

Bundled assets (paths relative to this skill's directory):

| Asset | Use it for |
|---|---|
| `references/01-bidding-strategy.md` | Module 0 brief template, evaluation/disqualification matrix, stakeholder map, differentiation, cost anchoring, flywheel |
| `references/02-document-architecture.md` | Standalone-page rule, attachment scale & orientation, four output modes & binding gutters, typography/color, cover edges, 3-way consistency, variable-injected templates |
| `references/03-preflight-checklist.md` | 14 gates with pass/fail criteria, remediation, sign-off matrix |
| `references/04-delivery-timeline.md` | Backward schedule T-72h → T-2.5h, concurrency protocol, logistics split |
| `references/tax-packs/` | Pluggable country tax-authority lint packs |
| `scripts/preflight_check.py` | Automated preflight (`--help` for options) |
| `scripts/build_tracks.py` | Four output modes (`build_dual_track.py` = legacy wrapper) |
| `examples/` | Anonymized manifest, HTML bid, USB tree, envelope text |

---

## Step 0 — Module 0: Day-0 Alignment Gate (before any drafting)

**Never jump from an RFP straight into drafting dozens of pages silently.**

1. **Within 2 hours of receiving the RFP**, produce a **1-page Kickoff Alignment Brief** for the human decision-maker (template in `references/01-bidding-strategy.md` §1):
   - (a) **Hard disqualification redlines** — sealing, envelope split, USB placement, mandatory forms, deadline, tax/license documents, signature/seal rules.
   - (b) **Human evaluator & approval-chain map** — who scores, who recommends, who approves, who pays; what each fears.
   - (c) **Backward-scheduled physical delivery timeline** — T-48h finance lock, T-12h test print, T-4h merge lock, T-2.5h hard print lock, submission slot.
   - (d) **First-time / capability blind-spot flags** — new tender type, new country tax regime, new printer/binding method, new portal upload, unfamiliar forms: anything needing early human judgment.
2. **Get a 15-minute owner alignment sign-off** on the brief **before** full drafting starts. Record it in the manifest (`alignment.kickoff_brief_completed`, `alignment.owner_alignment_signed`).
3. **Human-organization reality principles** (apply throughout):
   - Respect physical constraints: office printer margins, binding spine width, wet-ink signing time, traffic and courier buffers.
   - **Double the review buffer** on any team's first run of a new tender type (`alignment.first_time_tender_type: true`).
   - Evaluators skim: every commitment must be findable, legible, signed, and on its own page.

If the brief is not signed off, stop and produce it. Do not draft.

---

## Module A — Strategic Alignment (bid strategy × buyer decision × competitor state)

Details: `references/01-bidding-strategy.md`.

### A1. Buyer evaluation & disqualification matrix first
Before writing a paragraph, extract from the RFP:
- **Hard disqualification redlines**: sealing, envelope split, USB placement, mandatory forms, deadline, tax/license docs.
- **Scoring weights**: technical vs commercial vs qualification.
- **Hidden stakeholder map**: Procurement = compliance & price defense; Engineering/Operations = reliability & zero-downtime proof; Finance/Legal = tax, invoicing, payment compliance; Management = strategic partner risk.

Build a matrix: requirement → redline or score → weight → our evidence → page in bid → owner.

### A2. Competitor state & asymmetric differentiation
- Map likely competitors: OEMs (slow, expensive), small local workshops (cheap, unstructured, weak compliance, no data). Position in the defensible high-value quadrant: structured, compliant, data-backed, locally responsive.
- Convert real operational assets (equipment lifecycle logs, standardized diagnostic/repair templates, local spare-parts inventory, auditable SLAs) into **positive deviations** evaluators can score objectively.

### A3. Cost anchoring & "show capability, reserve freebies"
- Bind technical BOM and spare-parts pricing to **live inventory/ERP cost tables and OEM specifications**. Never gut-feel estimates. Record the cost source per line in the manifest (`cost_anchoring`).
- **Never volunteer non-mandatory "free" promises** in the bid. Show the capability and its benefit; hold optional value-adds as negotiation chips for clarification rounds (trade for share or payment terms).

### A4. Commercial & tax-compliance cleanliness
- Every commercial innovation (volume tiers, buyback/inventory collaboration, payment terms) is pre-vetted by Finance for local tax law: separate billing streams, accurate VAT/withholding wording, monthly vs annual filing accuracy, exact authority names.
- Use the matching country pack in `references/tax-packs/` and name it in `tax.pack`.

### A5. Finance lock at T-48h
Lock margin floors, payment/tax terms, and compliance letter templates at **T-48h**. After the lock, changes go through Finance only.

### A6. Bid-as-business-flywheel
Every tender permanently upgrades company assets: anonymized case/PO library, standardized service report templates, signed corporate policy sheets (Quality/OHS/Environment), updated compliance pack, reusable pricing/lifecycle models. Never write throwaway prose.

---

## Module B — Document Architecture & Visual/Print Engineering

Details: `references/02-document-architecture.md`.

### B1. Mandatory standalone-page rule (one document, one page, signature pinned to bottom)
Legal and formal commitment documents each occupy their **own dedicated page**, with signature/seal blocks pinned cleanly to the bottom, never split across pages: Bid Letter, Power of Attorney, Quality/SLA/Delivery/Price/Payment/Integrity commitments, Deviation Tables, Financial Explanation Letters, Corporate Policy Statements (Quality/OHS/Environment). Mark each with `class="standalone-doc"` and its signature block with `class="signature-block" data-pinned="bottom"`.

### B2. Attachment true-scale rule
- **A4 full-document originals** (purchase orders, tax registration certificates, business licenses, distributor certificates, tax receipts): crop scan borders, render **full-page, crisp**, so numbers, models, and stamps are effortlessly readable. `data-attachment-kind="a4-document" data-render="full-page"`.
- **Small physical IDs/booklets** (passports, visas, work permits, ID cards): render at **natural 1:1 physical size, centered**. Never stretch a small booklet to fill A4. `data-attachment-kind="physical-id" data-render="1:1"`.
- **Match the original's orientation**: landscape originals (wide certificates, landscape tax forms, wide POs, multi-column tables) go on a **dedicated landscape page** (`class="landscape-page"` + `@page landscape { size: A4 landscape; }`) or are rotated 90° to full-page width (`data-rotated="90"`). Never shrink a landscape document into a strip on a portrait page (Gate 8).
- **Real photos only**: use real operational photos, anonymize client nameplates, no generic stock photos.

### B3. Four output modes & binding gutters
| Mode | Geometry |
|---|---|
| `office-simplex` | self-print single-sided: every page binds LEFT — `@page { margin: 18mm 16mm 18mm <gutter>mm; }` |
| `office-duplex` | self-print double-sided, mirrored gutter — `@page :right { margin: 18mm 16mm 18mm <gutter>mm; }` (odd) / `@page :left { margin: 18mm <gutter>mm 18mm 16mm; }` (even) |
| `print-shop` | commercial press: `@page { marks: crop cross; bleed: 3mm; }`, 300 DPI assets, spine = sheets × paper thickness |
| `electronic` | screen/USB/portal: symmetric `@page { margin: 18mm 18mm 18mm 18mm; }`, optional paging seal |

Binding method → gutter (`print.binding_method`): **glue** 22–25 mm · **slide-bar** 24–28 mm (default; + 14 mm cover left spine band) · **punched** 26–30 mm. Never loose-leaf unless the RFP allows it.

- **Print Original**: tender signature pages left blank for wet-ink signature/seal.
- **Exception — historical corporate documents** (e.g., a corporate policy effective 1 January): carry their true historical effective date and identical signature/seal on **both** Original and Copies. List them in `dates.historical_policy_allowlist`.
- **Print Copy & Electronic**: consistent authorized signature + company seal + right-edge cross-page paging seal.
- **Cover edge discipline**: confirm physical printer capability (borderless vs standard office A4) and cover edge geometry **before** final lock; never guess bleed direction without a physical Page-1 test print.
- Generate outputs with `scripts/build_tracks.py --mode office-simplex|office-duplex|print-shop|electronic|all --binding glue|slide-bar|punched` (legacy `build_dual_track.py --mode print|both` still works).

### B4. Variable-injected templates (no stale dates)
**Never hand-edit an old client's letter.** Render letters from templates with variables `{{ tender_date }}`, `{{ client_name }}`, `{{ tender_id }}` so header, footer, and signature dates cannot drift and no previous client's name survives.

### B5. Three-way exact consistency
Cover declaration text, outer envelope/sealing-strip text, and the actual USB folder tree and filenames must match **character-for-character** (e.g., `01_Technical_Bid` / `02_Commercial_Bid`).

### B6. Typography, color & signature discipline
- One clean sans-serif font stack per script; no font mixing. Body light/regular (300–400), headings 500–600; body 9.5–10.5 pt, line-height 1.45–1.6.
- Give each volume its own primary color and sync it across **four surfaces**: cover, running header, outer envelope, sealing strip (`visual.volume_colors`, `visual.volume_color_surfaces`).
- Signature/seal assets keep their legal ink color (e.g., blue wet ink); never auto-grayscale them. Signature blocks are pinned to the page bottom with nothing after them, and wet-ink slots carry **no hint text** ("(Sign here)", "Wet-ink signature").

### B7. Freshness & validity
Record every qualification asset in `assets_validity` (`issued_date`, `valid_until`, `max_age_days`) and the price-list baseline in `pricing.baseline_date` / `pricing.max_age_days`; list retired phones, URLs, client names and tender IDs in `deprecated_values`. Gate 13 checks them against `dates.tender_date`.

### B8. Internal material never ships
Cost sheets, clarification strategy, negotiation elasticity, and internal critiques live outside the delivery tree. Any `internal_*` file inside the USB folder is a hard failure.

---

## Module C — Zero-Defect Delivery Pipeline & 14-Gate Preflight

Details: `references/03-preflight-checklist.md` and `references/04-delivery-timeline.md`.

### C1. Backward-scheduled hard gates (T = submission deadline)

| Gate | Must be true |
|---|---|
| **T-72h / Day-0** | Module 0 brief produced and signed off (within 2 h of RFP receipt) |
| **T-48h** | Finance lock: margin floors, payment/tax terms, compliance letter templates |
| **T-24h** | Content, pricing, tax/legal wording, attachment assets frozen |
| **T-12h** | First complete compiled PDF + automated preflight + **physical test print of cover + 3 sample pages** |
| **T-4h** | Review fixes closed; **SINGLE MERGE LOCK** — one owner compiles and publishes; others submit patches/assets only, never edit the same source concurrently |
| **T-2.5h** | **HARD PRINT LOCK** — ≥60 min print/bind/seal + ≥60 min travel/buffer + 30 min contingency. Never cross this line |
| **Submission** | Logistics owner delivers; receipt acknowledged |

### C2. Concurrency protocol
- One **merge owner** holds the source after T-4h. Contributors write to `patches/` or `assets/inbox/` with a change note.
- Archive superseded versions out of the working folder **before** syncing; never leave ` (1)` conflict copies.
- Keep **document compilation** separate from **delivery-day logistics** (printing, wet-ink stamping, binding, USB copy, envelope sealing, courier dispatch); name a logistics owner.

### C3. Role-based sign-off before executive review
Finance/Tax · Technical/Cost · Visual/Print · Scope/USB/Sync · Final QA. Record each in `signoffs` in the manifest; executive review happens only after all five.

### C4. The 14 gates

| # | Gate | Automated? |
|---|---|---|
| 1 | Zero internal jargon, nicknames, deprecated URLs/phones — text **and** images (shared forbidden-term config + OCR/metadata scan) | Yes (OCR optional) |
| 2 | TOC page numbers exactly match the document; no missing/duplicate entries | Yes |
| 3 | Sequential heading numbering; no duplicates or skips | Yes |
| 4 | Header vs signature dates; historical policy effective dates; template variable/date drift | Yes |
| 5 | Tax & regulatory terminology lint (manifest rules + country tax pack) | Yes |
| 6 | Cover / envelope / USB tree 3-way match + no `internal_*` in USB | Yes |
| 7 | Standalone pages, signature bottom-pinning, Original-vs-Copy stamp parity | Yes (structural) |
| 8 | Attachment scale (A4 full-page vs ID 1:1) & landscape originals on landscape pages | Yes (structural) |
| 9 | Sync hygiene: no ` (1)` conflict files, no superseded leftovers | Yes |
| 10 | Output mode & binding method margins/gutters (duplex mirroring, print-shop bleed/marks, no loose-leaf) | Yes |
| 11 | Visual contact-sheet eye-check of every modified page | Human/AI attestation |
| 12 | Physical Page-1 test print sign-off | Human attestation |
| 13 | Freshness: expired/stale certificates, stale price baseline, deprecated values | Yes |
| 14 | Typography, color discipline, four-surface volume color, clean bottom-pinned signatures | Yes (structural) |

Plus pipeline gates reported alongside: **M0** alignment sign-off, **S** domain sign-offs, **F** finance lock & cost anchoring.

### C5. Run the preflight

```bash
python3 scripts/preflight_check.py --manifest bid_manifest.yaml --report-dir /tmp/preflight
python3 scripts/preflight_check.py --manifest bid_manifest.yaml --strict   # warnings become failures
```

- Manifest: YAML or JSON (stdlib parser built in; PyYAML used if present). Paths are relative to the manifest.
- Inputs: HTML source and/or compiled PDF (`pdftotext`/`pdfinfo` used when installed), USB directory, envelope text.
- Output: `preflight_report.json` + `preflight_report.md`. **Exit 1 on any hard failure**, 2 on usage/manifest errors, 0 otherwise.
- Run at T-12h, after every merge, and at the T-4h lock.

### C6. Build the output modes

```bash
python3 scripts/build_tracks.py bid.html --mode all --binding slide-bar --out-dir /tmp/tracks
python3 scripts/build_tracks.py bid.html --mode print-shop --page-count 120 --paper-thickness-mm 0.1 --duplex
python3 scripts/build_tracks.py bid.html --mode electronic --paging-seal "ACME INDUSTRIAL SERVICES"
```

Then compile each HTML to PDF with the project's renderer and re-run the preflight on each output with `output.mode` set accordingly.

---

## Working procedure (summary)

1. **Step 0**: 1-page brief within 2 h → 15-min owner sign-off. Record in manifest.
2. **Module A**: evaluation/disqualification matrix, stakeholder map, competitor positioning, positive deviations, cost-anchored pricing, no volunteered freebies, tax pack chosen; finance lock at T-48h.
3. **Module B**: standalone pages with bottom-pinned signatures, true-scale attachments, variable-injected letters, four output modes, cover edge confirmed by test print, 3-way consistency.
4. **Module C**: follow the backward schedule, single merge lock at T-4h, domain sign-offs, run the 14-gate preflight, contact-sheet eye-check, physical Page-1 test print, hard print lock at T-2.5h, logistics owner delivers.
5. **Retro**: feed lessons and reusable assets back into templates (flywheel).

## Red lines
- No drafting before the Module 0 sign-off.
- No `internal_*` cost/clarification/strategy file in any delivery folder.
- No hand-edited letters from previous clients; no unresolved `{{ variables }}`.
- No volunteered non-mandatory free promises.
- No concurrent edits of the source after the T-4h merge lock.
- No crossing the T-2.5h hard print lock.
- No submission with an open hard failure in the preflight report.
