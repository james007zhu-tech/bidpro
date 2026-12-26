# 03 — Preflight Checklist: 12-Gate Zero-Defect QA

Run `scripts/preflight_check.py --manifest <manifest>` at T-12h, after every merge, and at the T-4h lock. Exit code 1 = hard failure. Gates 11 and 12 (and the pipeline sign-offs) are verified from recorded attestations in the manifest.

Status legend: **FAIL** blocks submission · **WARN** must be reviewed · **MANUAL** needs attestation · **PASS**.

## Pipeline gates (reported with the 12)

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

## The 12 gates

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

### Gate 8 — Attachment orientation & scale
- **Checks:** A4 documents rendered full-page; physical IDs rendered 1:1 (rendered width within tolerance of physical width); orientation declared.
- **Fail:** stretched ID, A4 document rendered as thumbnail, missing scale declaration.
- **Remediation:** re-export at the correct scale.

### Gate 9 — Cloud/local sync hygiene
- **Checks:** no conflict copies (`name (1).ext`, `name (2).ext`, `copy of`), no superseded leftovers (`_old`, `superseded`, `_draft`, `.bak`, `~$`, trailing `~`), no OS junk (`.DS_Store`, `Thumbs.db`) in the delivery and working folders.
- **Fail:** any such file.
- **Remediation:** archive superseded versions outside the target folder first, then sync.

### Gate 10 — Print vs Electronic margins
- **Checks:** print track left margin 24–28 mm and larger than the right margin; electronic track symmetric margins.
- **Fail:** wrong margin for the declared track.
- **Remediation:** rebuild with `build_dual_track.py --mode <track>`.

### Gate 11 — Visual contact-sheet eye-check
- **Checks:** `attestations.visual_contact_sheet.checked` true, with reviewer and page list covering every modified page.
- **Manual:** render all pages as a contact sheet (e.g., page thumbnails) and inspect each modified page for overflow, overlap, broken images, orphan headings, and low-resolution scans.

### Gate 12 — Physical Page-1 test print sign-off
- **Checks:** `attestations.physical_page1_test_print.signed_off` true, with printer, date, and cover-edge result.
- **Manual:** print cover + 3 sample pages at T-12h on the actual printer; confirm margins, cover edges, color, and legibility.

## Sign-off matrix

| Domain | Owner role | Confirms | Manifest key |
|---|---|---|---|
| Finance/Tax | Finance lead | margins, payment/tax terms, authority wording | `signoffs.finance_tax` |
| Technical/Cost | Technical lead | scope, BOM, cost anchoring, deviations | `signoffs.technical_cost` |
| Visual/Print | Design/print owner | layout, standalone pages, attachments, margins, cover edges | `signoffs.visual_print` |
| Scope/USB/Sync | Bid coordinator | required contents, 3-way match, no internal files, sync hygiene | `signoffs.scope_usb_sync` |
| Final QA | QA reviewer | preflight clean, contact sheet, test print | `signoffs.final_qa` |
| Executive review | Managing executive | go / no-go | after all five |
