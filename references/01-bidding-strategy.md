# 01 — Bidding Strategy

How to win, not just comply. Read this after the Day-0 alignment gate and before drafting.

## 1. Module 0 — Day-0 Kickoff Alignment Brief (1 page, within 2 hours of RFP receipt)

Pricing is math. Tendering is a human-organization trust and compliance ritual: a committee of people, under time pressure, judges a physical artifact and the organization behind it. Models do not innately grasp print ergonomics, committee psychology, or workflow friction, so alignment with the human decision-maker comes first.

**Rule:** never jump from an RFP into drafting silently. Produce the brief, get a 15-minute owner sign-off, then draft.

### Brief template

```markdown
# Kickoff Alignment Brief — {{ tender_id }} / {{ client_name }}
Prepared: <date time>   Submission deadline (T): <date time>   Owner sign-off: [ ] pending  [ ] signed <time>

## A. Hard disqualification redlines
| # | Redline (from RFP clause) | Our response | Owner | Evidence needed |
|---|---|---|---|---|
| 1 | Sealed envelope, split technical/commercial | | | |
| 2 | USB contents and folder names exactly as declared | | | |
| 3 | Mandatory forms, signatures, seals | | | |
| 4 | Deadline and submission location/portal | | | |
| 5 | Tax registration, licenses, certificates validity | | | |

## B. Human evaluator & approval-chain map
| Role | Person/function | What they score or fear | What they need to see |
|---|---|---|---|
| Procurement | | compliance, price defense | clean forms, defensible price |
| Engineering / Operations | | reliability, downtime | proof, SLA, response times |
| Finance / Legal | | tax, invoicing, payment | correct tax wording, terms |
| Management (approver) | | partner risk, strategy | capability, stability, references |

## C. Backward-scheduled physical delivery timeline
| Gate | Date/time | Owner |
|---|---|---|
| T-48h finance lock | | Finance |
| T-24h content freeze | | Bid lead |
| T-12h first PDF + preflight + test print (cover + 3 pages) | | Merge owner |
| T-4h single merge lock | | Merge owner |
| T-2.5h hard print lock | | Logistics owner |
| Submission | | Logistics owner |

## D. First-time / capability blind-spot flags
| Flag | Why it matters | Human judgment needed from | By when |
|---|---|---|---|
| First tender of this type? | double review buffers | | |
| New country / tax regime? | authority names, filings | Finance | |
| New printer / binding / cover stock? | margins, bleed | Print owner | |
| Portal upload or physical delivery? | file size, naming | | |
```

### Human-organization reality principles
- Design for an evaluator flipping a bound binder: tabs, standalone commitment pages, legible scans, signatures where the eye expects them (bottom of the page).
- Respect physical constraints: office printers cannot always print borderless; binding eats the left margin; wet-ink signing and sealing take real minutes; traffic and couriers are unpredictable.
- Double the review buffer on any team's first run of a new tender type.

Record the outcome in the manifest:

```yaml
alignment:
  kickoff_brief_completed: true
  owner_alignment_signed: true
  first_time_tender_type: false
```

## 2. Buyer evaluation & disqualification matrix

Extract three layers from the RFP before writing:

1. **Hard disqualification redlines** — sealing, envelope split, USB placement, mandatory forms, deadline, tax/license documents, signature and seal rules. Any miss = out, regardless of quality.
2. **Scoring weights** — technical vs commercial vs qualification; sub-criteria and their points.
3. **Hidden stakeholder map** — see §3.

| Requirement | Clause | Type (redline / scored) | Weight | Our evidence | Bid location | Owner | Status |
|---|---|---|---|---|---|---|---|
| Example: audited statements, last 2 years | 4.2 | redline | — | statements PDF | Annex B | Finance | ready |

Order the bid so the highest-weighted scored criteria are easiest to find.

## 3. Stakeholder map

| Stakeholder | Primary concern | Bid answer |
|---|---|---|
| Procurement | compliance and ability to defend the price internally | complete forms, transparent price build-up, comparable scope |
| Engineering / Operations | reliability, zero downtime | response times, spare-parts availability, lifecycle data, standardized reports |
| Finance / Legal | tax, invoicing, payment compliance | correct authority names, VAT/withholding wording, clean payment terms |
| Management | strategic partner risk | stability, references, governance, data security and ownership |

Map the approval chain: who evaluates → who recommends → who approves → who pays. A bid that satisfies the evaluator but gives the approver no defensible reason to choose it is weak.

## 4. Competitor state & asymmetric differentiation

| Competitor type | Typical strength | Typical weakness | Our counter |
|---|---|---|---|
| OEM / manufacturer service arm | brand, genuine parts | slow, expensive, rigid | local response, lifecycle cost, flexibility |
| Small local workshop | low price | unstructured, weak compliance, no data | documented process, compliance pack, auditable SLA |
| Generalist trader | breadth | shallow technical depth | technical proof, diagnostics |

Position in the **defensible high-value quadrant**: structured + compliant + data-backed + locally responsive.

### Positive deviations
Turn real operational assets into deviations the evaluator can score objectively:

| Asset | Positive deviation statement | Proof attached |
|---|---|---|
| Equipment lifecycle logs | "Each serviced asset has a traceable history record" | anonymized sample record |
| Standardized diagnostic/repair templates | "Every repair delivered with a standard inspection report" | template |
| Local spare-parts inventory | "Critical spares stocked locally, dispatch within X hours" | stock list excerpt |
| Auditable SLAs | "Response and completion times reported monthly" | SLA report sample |

State deviations in the deviation table as positive, with evidence references.

## 5. Cost anchoring & "show capability, reserve freebies"

- Bind technical BOM and spare-parts pricing to **live inventory/ERP cost tables and OEM specifications**. No gut-feel estimates. Keep the cost source traceable internally (never in the delivery pack).
- **Never volunteer non-mandatory "free" promises** in the bid. Writing a high-value service (digital system access, health checks, training) as "free" makes it look cheap and invites suspicion that unit prices are inflated.
- Instead, describe the capability and its concrete benefit to each stakeholder. Hold optional value-adds as **negotiation chips** for clarification rounds, to trade for share or payment terms.
- Include a data ownership and confidentiality statement when offering data-driven services.

Manifest:

```yaml
cost_anchoring:
  source: "ERP inventory cost export <date> + OEM price list <version>"
  all_lines_anchored: true
value_adds:
  volunteered_free_promises: []
  reserved_for_clarification:
    - "Quarterly equipment health review"
```

## 6. Commercial & tax-compliance cleanliness

Every commercial innovation — volume tiers, buyback or inventory collaboration, payment terms — is pre-vetted by Finance against local tax law:
- separate billing streams where the law requires it;
- accurate VAT and withholding-tax wording;
- monthly vs annual filing described correctly;
- exact names of filing authorities (tax authority vs company registry vs social security body are different institutions).

Select the country pack in `references/tax-packs/` and set `tax.pack` in the manifest. Add tender-specific rules under `tax.rules`.

## 7. Finance lock at T-48h

At T-48h Finance locks: margin floors, payment and tax terms, compliance letter templates. Later changes require Finance re-approval and are logged.

## 8. Bid-as-business-flywheel

Make bidding a plus, not a drag. After each tender, upgrade permanent assets:
- anonymized case / purchase-order library;
- standardized service and inspection report templates;
- signed corporate policy sheets (Quality / OHS / Environment);
- compliance pack (registrations, certificates, licenses with expiry tracking);
- reusable pricing and lifecycle-cost models;
- lessons learned → checklist updates.

Never write throwaway prose: write reusable modules with client-specific variables.
