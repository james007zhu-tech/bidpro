# Tax Pack: generic

Jurisdiction-neutral baseline. Copy and adapt for a specific country.

```yaml
rules:
  - id: generic-pretax-vs-inclusive
    type: forbid
    pattern: "(?i)tax[- ]inclusive price excluding (vat|tax)"
    severity: fail
    message: "Contradictory price basis: a price cannot be both tax-inclusive and exclude tax. State pre-tax or tax-inclusive consistently."
  - id: generic-vat-vs-wht
    type: forbid
    pattern: "(?i)vat\s+(is\s+)?withh(e|o)ld"
    severity: warn
    message: "VAT and withholding tax are different mechanisms. Check whether withholding tax was meant."
  - id: generic-monthly-annual-mix
    type: forbid
    pattern: "(?i)annual (vat|tax) return (is )?filed (monthly|(every|each) month)"
    severity: fail
    message: "Monthly and annual filings are mixed up. State the correct filing frequency."
  - id: generic-placeholder-authority
    type: forbid
    pattern: "(?i)\b(TBD|TODO|XX+)\s+(tax|revenue)\s+(authority|office|department)"
    severity: fail
    message: "Placeholder authority name. Use the exact official name of the filing authority."
  - id: generic-price-basis-stated
    type: require
    pattern: "(?i)(excluding|excluding of|exclusive of|including|inclusive of|pre-tax|before)\s+(vat|tax)|(vat|tax)[- ](exclusive|inclusive)"
    severity: warn
    message: "No price basis found (pre-tax vs tax-inclusive). State clearly whether prices include tax."
```
