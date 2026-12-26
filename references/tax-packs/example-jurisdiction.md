# Tax Pack: example-jurisdiction (template)

Template for a country pack. Replace the fictional authority names with the official names of the target jurisdiction, and keep the three institutions separate:

| Institution (fictional) | Responsibility |
|---|---|
| **National Revenue Authority (NRA)** | VAT, corporate income tax, withholding tax; monthly and annual tax returns |
| **Business Registry Office (BRO)** | company registration, shareholder and director records, annual financial statement filing |
| **Social Insurance Fund (SIF)** | employer and employee social contributions, monthly contribution filings |

```yaml
rules:
  - id: ex-registry-not-tax-filer
    type: forbid
    pattern: "(?i)(vat|withholding tax|corporate income tax)[^.]{0,60}(filed|submitted|paid)\s+(to|with)\s+(the\s+)?Business Registry Office"
    severity: fail
    message: "Tax returns are filed with the National Revenue Authority, not the Business Registry Office."
  - id: ex-social-not-tax-filer
    type: forbid
    pattern: "(?i)(vat|corporate income tax)[^.]{0,60}(filed|submitted|paid)\s+(to|with)\s+(the\s+)?Social Insurance Fund"
    severity: fail
    message: "Tax returns are filed with the National Revenue Authority, not the Social Insurance Fund."
  - id: ex-registry-annual-statements
    type: forbid
    pattern: "(?i)annual financial statements[^.]{0,60}(filed|submitted)\s+(to|with)\s+(the\s+)?National Revenue Authority"
    severity: warn
    message: "Annual financial statements are filed with the Business Registry Office in this template jurisdiction. Verify."
  - id: ex-monthly-vat
    type: forbid
    pattern: "(?i)vat return[^.]{0,40}(annually|once a year)"
    severity: fail
    message: "VAT returns are filed monthly in this template jurisdiction."
  - id: ex-social-monthly
    type: forbid
    pattern: "(?i)social (insurance|security) contributions?[^.]{0,40}(annually|once a year)"
    severity: fail
    message: "Social contributions are filed monthly in this template jurisdiction."
```
