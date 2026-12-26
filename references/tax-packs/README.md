# Pluggable Tax-Authority Lint Packs

A tax pack is a country (or jurisdiction) rule set consumed by `scripts/preflight_check.py` Gate 5. Select it in the bid manifest:

```yaml
tax:
  pack: generic          # loads references/tax-packs/generic.md
  rules: []              # optional tender-specific rules, same format
```

`tax.pack` may also be a relative or absolute path to a pack file.

## Pack format

Rules live in a fenced `yaml` block inside the pack file:

```yaml
rules:
  - id: example-forbidden
    type: forbid          # forbid | require
    pattern: "(?i)regex"  # Python regular expression, matched against bid text
    severity: fail        # fail | warn (default fail)
    message: "What is wrong and how to fix it"
```

- `forbid`: the pattern must NOT appear.
- `require`: the pattern MUST appear at least once (use for mandatory declarations).

## Authoring guidance
- Keep the **tax authority**, the **company registry**, and the **social security body** distinct; bids often name the wrong institution for a filing.
- Separate **monthly** and **annual** filings explicitly.
- Separate **pre-tax (tax-exclusive)** and **tax-inclusive** amounts.
- Separate **VAT** from **withholding tax**.
- Finance owns each pack. Review packs when regulations change.

## Included packs
| Pack | Scope |
|---|---|
| `generic.md` | Jurisdiction-neutral baseline rules |
| `example-jurisdiction.md` | Template showing how to encode a country pack with three distinct authorities |
