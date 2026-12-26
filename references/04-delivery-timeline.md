# 04 — Delivery Timeline & Concurrency Protocol

T = submission deadline. Schedule backward. All times are local to the submission location.

## 1. Backward schedule

| Gate | Timing | Exit criteria | Owner role |
|---|---|---|---|
| **Day-0 / T-72h alignment** | within 2 h of RFP receipt; no later than T-72h | 1-page kickoff brief (redlines, evaluator/approval map, physical timeline, blind-spot flags) + 15-min owner sign-off | Bid lead + decision owner |
| Strategy & drafting | Day-0 → T-48h | evaluation matrix, stakeholder map, differentiation, draft structure | Bid lead, Technical |
| **T-48h Finance lock** | T-48h | margin floors, payment/tax terms, compliance letter templates locked | Finance |
| **T-24h content freeze** | T-24h | content, pricing, tax/legal wording, attachment assets frozen | Bid lead |
| **T-12h first compile** | T-12h | first complete compiled PDF + automated preflight + physical test print of cover + 3 sample pages | Merge owner + print owner |
| Fix window | T-12h → T-4h | all review findings closed; domain sign-offs recorded | Domain owners |
| **T-4h single merge lock** | T-4h | one owner compiles and publishes final source; final preflight clean | Merge owner |
| Production | T-4h → T-2.5h | final PDFs, print-ready files handed to logistics | Merge owner |
| **T-2.5h hard print lock** | T-2.5h | printing must start no later than this | Logistics owner |
| Logistics | T-2.5h → submission | ≥60 min printing/binding/sealing + ≥60 min travel/buffer + 30 min contingency | Logistics owner |
| Submission | T | receipt acknowledged and recorded | Logistics owner |

**Never cross the T-2.5h hard print lock.** If the final files are not ready, escalate immediately; do not compress printing, sealing, or travel.

### First-time buffer
On a team's first run of a new tender type, double every review buffer (e.g., move the first compile to T-24h and the merge lock to T-8h) and add a dry-run print.

## 2. Multi-agent / multi-person concurrency protocol

1. **Single source of truth.** One working source file (or one source folder) per track. Everyone else proposes changes.
2. **Before T-4h:** parallel work allowed on separate sections or assets; integrate through the merge owner at agreed sync points.
3. **At T-4h — SINGLE MERGE LOCK:** only ONE owner compiles and publishes. Other contributors submit patches/assets only and **never edit the same HTML/source file concurrently**.
4. **Patch format:** `patches/<time>_<contributor>_<topic>` containing the changed fragment or asset plus a note: what changed, why, pages affected.
5. **After each merge:** rebuild, regenerate TOC, run preflight, refresh contact sheet for modified pages.
6. **Version naming:** `<tender_id>_<track>_v<major>.<minor>`. No "final_final" names.

## 3. Sync hygiene
- Archive superseded versions **out of** the working and delivery folders before syncing cloud/local copies.
- Conflict copies (`file (1).pdf`) mean two writers touched the same file: resolve manually, never ship.
- Preflight Gate 9 scans for these.

## 4. Production vs delivery-day logistics split

Document compilation and delivery-day logistics are different jobs with different owners.

| Compilation (merge owner) | Logistics (logistics owner) |
|---|---|
| final source, PDFs, preflight | printing Original and Copies |
| print-ready track files | wet-ink signatures and seals, paging seal |
| USB folder tree master list | binding, tab dividers |
| envelope text master | USB copy and verification on a separate computer |
| | envelope sealing, labeling |
| | courier dispatch / physical submission, receipt |

Handover checklist: final PDF checksums, copy counts, envelope text, USB tree list, submission address and time, contact for receipt.

## 5. Role-based sign-off before executive review
Finance/Tax · Technical/Cost · Visual/Print · Scope/USB/Sync · Final QA — all recorded before the executive go/no-go.

## 6. Escalation
- Any hard preflight failure after T-4h → merge owner decides fix vs rollback to last clean build.
- Any risk of missing T-2.5h → notify decision owner immediately with options (reduce scope of fixes, use last clean build).
