# 03 — Preflight Checklist: 14-Gate Zero-Defect QA

Run `scripts/preflight_check.py --manifest <manifest>` at T-12h, after every merge, and at the T-4h lock. Exit code 1 = hard failure. Gates 11 and 12 (and the pipeline sign-offs) are verified from recorded attestations in the manifest.

Status legend: **FAIL** blocks submission · **WARN** must be reviewed · **MANUAL** needs attestation · **PASS**.

## Pipeline gates (reported with the 14)

### M0 — Day-0 alignment
- **Pass:** `alignment.kickoff_brief_completed` and `alignment.owner_alignment_signed` are true.
- **Fail:** drafting proceeded without the brief or the 15-minute owner sign-off.
- **Remediation:** produce the 1-page brief (`01-bidding-strategy.md` §1) and hold the alignment.

### S — Domain sign-offs before executive review
- **Pass:** `signoffs.finance_tax`, `technical_cost`, `visual_print`, `scope_usb_sync`, `final_qa` all true.
- **Remediation:** route to the missing domain owner; executive review only after all five.

### F — Finance lock & cost anchoring
- **Pass:** margin floors, payment/tax terms, compliance templates locked at T-48h; every price line anchored to live inventory/ERP cost and OEM specs; no volunteered non-mandatory free promises.
- **Remediation:** Finance re-validates; replace estimates with sourced costs; move freebies to clarification chips.

## The 14 gates

### Gate 1 — Forbidden internal jargon, nicknames, deprecated URLs, phone numbers (text + images)
- **Checks:** bid text, PDF text, USB file/folder names, image filenames, image metadata (EXIF/XMP/PNG text/comments), SVG text, and OCR text of embedded images against the **shared forbidden-term list** (`forbidden.shared_terms_file`) plus manifest lists (`terms`, `nicknames`, `deprecated_urls`, `phones`).
- **Pass:** zero hits.
- **Fail:** any hit in text, names, metadata, or OCR.
- **Warn:** images present but OCR engine unavailable, or `forbidden.require_shared_terms_file` not satisfied.
- **Remediation:** replace with public wording; re-export images without internal labels; strip metadata; chart-generation scripts must read the same shared list.
- **Image gate hook:** `--ocr auto|on|off`; OCR uses `tesseract` when installed.

### Gate 2 — TOC-to-page consistency
- **Checks:** every TOC entry has a page number; no duplicate entries; each entry's page equals the target heading's actual page (PDF page text when a PDF is given, otherwise `data-page`).
- **Fail:** missing page column, duplicate entry, mismatch, or TOC entry pointing to a missing heading.
- **Remediation:** regenerate the TOC from the compiled output.

### Gate 3 — Sequential heading numbering
- **Checks:** numbered headings in document order; at each level numbers increase by exactly 1; children restart at 1 under a new parent.
- **Fail:** duplicate or skipped numbers.
- **Remediation:** renumber and update cross-references and TOC.

### Gate 4 — Dates, historical policies, variable/date drift
- **Checks:** header date = signature date = `dates.tender_date`; historical policy pages carry their allowlisted effective date; no unresolved `{{ variable }}`; required variables (`tender_date`, `client_name`, `tender_id`) appear; no `variables.stale_values` (previous client names, IDs, dates).
- **Fail:** any drift, unresolved variable, stale value, or historical policy with the wrong date.
- **Remediation:** re-render from the variable template; never patch dates by hand.

### Gate 5 — Tax & regulatory terminology lint
- **Checks:** rules from the country pack (`tax.pack` → `references/tax-packs/<pack>.md`) plus `tax.rules` in the manifest. Each rule is a forbidden pattern or a required phrase.
- **Fail:** forbidden pattern found, required phrase missing.
- **Remediation:** Finance corrects wording; update the pack if the rule is general.

### Gate 6 — Three-way consistency + internal file ban
- **Checks:** cover declaration list = envelope list = USB top-level tree, character-for-character; no `internal_*` file or folder anywhere in the USB tree.
- **Fail:** any mismatch or any `internal_*` entry.
- **Remediation:** regenerate cover, envelope, and USB from one source list; move internal files out.

### Gate 7 — Standalone pages, signature bottom-pinning, Original-vs-Copy stamp parity
- **Checks:** every document in `standalone_documents.required` exists as a standalone page; its signature block is pinned to the bottom; print Original leaves wet-ink slots blank on tender signature pages; historical policy pages are stamped identically on Original and Copies; Copy/Electronic carry signature + seal.
- **Fail:** missing standalone document, unpinned signature, stamped Original tender page, blank historical policy, parity mismatch.
- **Remediation:** split pages, pin signature blocks, fix stamp plan.

### Gate 8 — Attachment true-scale, orientation & portrait/landscape match
- **Checks:** A4 documents rendered full-page; physical IDs rendered 1:1 (rendered width within tolerance of physical width); orientation declared. Since v1.3 also the aspect ratio of each attachment asset (real image/SVG dimensions or `data-width`/`data-height`/`width`/`height`): a landscape original (`width / height > 1.15`) must sit on a landscape page (`class="landscape-page"` or `data-orientation="landscape"`) or be rotated 90° (`data-rotated="90"`). Physical IDs/booklets and operational photos are exempt.
- **Fail:** stretched ID, A4 document rendered as thumbnail, missing scale declaration, landscape original squeezed into a portrait page.
- **Remediation:** re-export at the correct scale.

### Gate 9 — Cloud/local sync hygiene
- **Checks:** no conflict copies (`name (1).ext`, `name (2).ext`, `copy of`), no superseded leftovers (`_old`, `superseded`, `_draft`, `.bak`, `~$`, trailing `~`), no OS junk (`.DS_Store`, `Thumbs.db`) in the delivery and working folders.
- **Fail:** any such file.
- **Remediation:** archive superseded versions outside the target folder first, then sync.

### Gate 10 — Output mode & binding method margins/gutters
- **Checks:** `output.mode` (`office-simplex`, `office-duplex`, `print-shop`, `electronic`; legacy `output.track: print` → `office-simplex`) and `print.binding_method` (`glue` 22–25 mm, `slide-bar` 24–28 mm, `punched` 26–30 mm; default `slide-bar` for office modes).
  - `office-simplex`: left gutter within the binding range and larger than the right margin; slide-bar expects the cover left spine band.
  - `office-duplex`: `@page :right` and `@page :left` exist, are mirrored, odd pages gutter left, even pages gutter right, gutter within range.
  - `print-shop`: `bleed: 3mm` and `marks: crop …` present.
  - `electronic`: symmetric margins.
- **Fail:** gutter outside the binding range, missing or unmirrored duplex rules, missing bleed/crop marks, asymmetric electronic margins, `loose-leaf` without `print.allow_loose_leaf: true`, unknown mode or binding.
- **Remediation:** rebuild with `build_tracks.py --mode <mode> --binding <method>`.

### Gate 11 — Visual contact-sheet eye-check
- **Checks:** `attestations.visual_contact_sheet.checked` true, with reviewer and page list covering every modified page.
- **Manual:** render all pages as a contact sheet (e.g., page thumbnails) and inspect each modified page for overflow, overlap, broken images, orphan headings, and low-resolution scans.

### Gate 12 — Physical Page-1 test print sign-off
- **Checks:** `attestations.physical_page1_test_print.signed_off` true, with printer, date, and cover-edge result.
- **Manual:** print cover + 3 sample pages at T-12h on the actual printer; confirm margins, cover edges, color, and legibility.

### Gate 13 — Document freshness, expiration & deprecated values
- **Checks:** `assets_validity` entries (`asset_id`, `name`, `issued_date`, `valid_until`, `max_age_days`) and `pricing.baseline_date` / `pricing.max_age_days`, compared with `dates.tender_date`; `deprecated_values` scanned in HTML, PDF and envelope text.
- **Fail:** `valid_until` earlier than the tender date (expired passport, visa, work permit, license, authorization, quote validity); issued more than `max_age_days` before the tender date (stale registration extract, outdated certificate, stale price list); any deprecated value (old phone, old portal URL, former title, previous client name or tender ID) found.
- **Warn:** `valid_until` within 30 days after the tender date (may lapse during evaluation); no `assets_validity` declared. Warnings fail under `--strict`.
- **Exception:** historical corporate policies listed in `dates.historical_policy_allowlist` keep their historical effective date and are not treated as stale.
- **Remediation:** obtain fresh certificates, refresh the price baseline, replace outdated contact details and names.

### Gate 14 — Typography, color discipline & signature bottom-pinning
- **Checks:** every `.standalone-doc` is a flex column with `.signature-block { margin-top: auto; }` and `data-pinned="bottom"`, and nothing except the page footer follows the signature block; wet-ink slots contain no hint text ("(Sign here)", "Wet-ink signature", "亲笔签名", "签字处"); one sans-serif font stack per script with no serif/comic/mixed families; body weight 300–400 (no bold body or large all-bold blocks); body size 9.5–10.5 pt and line-height 1.45–1.6; no `filter: grayscale` on signature/seal assets; `visual.volume_colors` distinct per volume and `visual.volume_color_surfaces` identical across Cover, Running Header, Outer Envelope and Sealing Strip; photos marked `data-photo="real"` (no stock photos, nameplates anonymized).
- **Fail:** trailing text/spacer after a signature, floating signature, hint text in a slot, mixed or non-sans fonts, bold body text, body size/line-height out of range, grayscaled signature/seal, volumes sharing a color or unsynced surfaces, stock photo or un-anonymized nameplate.
- **Warn:** volume colors declared without surface sync data; photo without a `data-photo` declaration.
- **Remediation:** fix the stylesheet/markup, restore color signature assets, sync the volume color on all four surfaces.

## Sign-off matrix

| Domain | Owner role | Confirms | Manifest key |
|---|---|---|---|
| Finance/Tax | Finance lead | margins, payment/tax terms, authority wording | `signoffs.finance_tax` |
| Technical/Cost | Technical lead | scope, BOM, cost anchoring, deviations | `signoffs.technical_cost` |
| Visual/Print | Design/print owner | layout, standalone pages, attachments, margins, cover edges | `signoffs.visual_print` |
| Scope/USB/Sync | Bid coordinator | required contents, 3-way match, no internal files, sync hygiene | `signoffs.scope_usb_sync` |
| Final QA | QA reviewer | preflight clean, contact sheet, test print | `signoffs.final_qa` |
| Executive review | Managing executive | go / no-go | after all five |
