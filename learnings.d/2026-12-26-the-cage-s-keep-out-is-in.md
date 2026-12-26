## 2026-12-26 [pcb][layout] The cage's keep-out is in the standard, not the footprint
Found on a 4-layer optics test board, worked as #2154. Twelve slow nets ran
through the areas under its SFP, QSFP and OSFP cages where the module standards
let in no trace, or only chassis ground. The cage's metal floor lies there. The
footprints don't show the areas, nobody had declared them, and `keepout_gen`
and `check_keepout` both started from the declaration, so nothing spoke.

The areas now sit in `reference/connector_mating.yaml` (`trace_keepouts`), each
row with the figure and page it was read from. `keepout_gen` draws them unasked,
`rules_gen` writes the rule that lets ground in and holds other nets out, and
the routers keep to it. A cage whose drawing nobody has read is reported by
name (`keepout_unread`), so a missing row isn't taken for a pass.

Lesson: before you route under a connector that has a cage, open the module
standard's host-board drawing and draw the areas it hatches.

Triage: now L3 | target L3 | owner scripts/lib/connkeep.py | status done | note reference/connector_mating.yaml trace_keepouts; keepout_gen, rules_gen, check_keepout and the routers read it; tests/test_connkeep.py, mutant keepout-connector-unread
