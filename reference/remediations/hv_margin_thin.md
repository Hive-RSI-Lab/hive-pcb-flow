# hv_margin_thin

An outer-layer gap between two nets more than 30 V apart meets its clearance by less than the
etch tolerance (default 0.05 mm), or sits under the board's own DRU rule while still meeting
IPC-2221. One warning per (net pair, layer), placed at the thinnest such gap.

- Emitted by: scripts/check_creepage.py (`sweep_pair`, #1585)   Gate: verify (P8)
- Severity: warning. Fixer domain: placement (same scripts as creepage).
- Fields on the violation: pos, layer, net, other_net, delta_v, spacing_mm, required_mm (the
  binding figure), ipc_mm, rows, margin_mm (spacing less required; negative when under a DRU
  rule), etch_tolerance_mm, item / other_item (of the thinnest gap), thin_count (thin gaps on
  that layer), thin_at (positions of the first 20, thinnest first), dru_rule when a board rule
  binds, rule_within_tolerance naming a board rule that itself sits less than the tolerance over
  IPC, netless when the other side is copper on no net.

## Why it matters
The gap is drawn, not built. Outer copper etches wider or narrower than drawn by a few hundredths
of a millimetre, so a 0.62 mm gap against a 0.60 mm requirement passes the check and may fail
on the board. When the DRU rule binds (it is larger than IPC, e.g. a margin the owner chose), a
gap under it but over IPC is already a DRC error; it is reported here so the two reports agree.

## Is it real?
- Pins of one footprint are skipped (the vendor's land pattern), as are inner layers.
- A gap under the IPC figure is a `creepage` error, not this warning.
- `--etch-tolerance MM` sets the tolerance (0 turns it off). Use the fab's stated etch tolerance
  if you have it.

## Fix
1. rule_within_tolerance set (rules_gen writes its HV rules at exactly the IPC figure): the
   router held every gap to the rule, so the rule is the fix. Raise it to the figure in the
   message (IPC + tolerance) and reroute; moving gaps one by one does not scale. The .kicad_dru
   is not a fixer's file to edit - put the change in OPEN.
2. Otherwise widen each gap in thin_at by at least the amount in the message: move the track
   (router) or the part (placement).
3. If the margin is accepted (the fab holds tighter tolerance), say so in the report with the
   fab's figure and re-run with that `--etch-tolerance`.

## Verify
```
bin/pcb-flow check_creepage --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1585
- check_creepage.py `dru_binding`, `sweep_pair`, `_thin_warning`
