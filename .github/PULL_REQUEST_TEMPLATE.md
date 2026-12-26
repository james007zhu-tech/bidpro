## Summary

<!-- What does this change and why? -->

## Type of change
- [ ] Skill workflow (`SKILL.md`)
- [ ] Reference guide (`references/`)
- [ ] Tax pack (`references/tax-packs/`)
- [ ] Preflight / build script (`scripts/`)
- [ ] Documentation

## Checklist
- [ ] `SKILL.md` stays under 450 lines and uses no runtime-specific tool names in core logic
- [ ] `python3 scripts/preflight_check.py --manifest examples/sample_bid_manifest.yaml` still passes
- [ ] `python3 scripts/build_dual_track.py examples/sample_bid.html --mode both --out-dir /tmp/tracks` still works
- [ ] `bash -n scripts/install.sh` passes
- [ ] All content is anonymized (fictional organizations only; no real client data, prices, contacts, or internal identifiers)
- [ ] No copyrighted book text is reproduced
