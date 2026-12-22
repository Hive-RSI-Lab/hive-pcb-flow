## 2026-12-22 [erc][gate] The gate passed a half-typed schematic

Found working #1605, 2026-12-22. Reviews of built boards found three things gate.py let through: a schematic with 44 of its 56 multi-pin symbol pins typed passive (it warned only when every pin was), a stored verify_all.json that skipped checks the gate's own run had judged, and a release with no written bring-up plan.

Now the ERC gate warns from 75% passive over the ICs (connectors, switches and discretes left out, by the placed reference) and names each IC with no typed pin. A verify gate warns when the stored report lacks a verdict it has itself. verify_release fails while the workspace has no bringup/plan.md.

Lesson: a warning that fires only at 100% misses the board that is 80% wrong; set it on the share, over the parts it applies to.

Triage: now L2 | target L2 | owner scripts/gate.py | status done | note tests/test_erc_pin_types.py, tests/test_gate_record.py
