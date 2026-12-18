# hv_net_unruled

A net declared above 30 V in constraints.json `voltages` has no net-wide clearance rule in the
board's .kicad_dru that holds it to its own IPC-2221 figure, on outer tracks or at lands.

- Emitted by: scripts/check_creepage.py (`unruled_nets`, #1585)   Gate: verify (P8)
- Severity: warning. Fixer domain: review - the fix is the rule file, not copper.
- Fields on the violation: net, voltage, rows [track row, land row], required_mm [track, land],
  dru_mm [figure the rules give for each, or null], dru_rules (the rules that hold), msg.

## Why it matters
check_creepage measures the copper against IPC-2221 after routing. The router and KiCad DRC only
know the .kicad_dru. With no rule holding the net, copper is routed at the default clearance and
DRC passes it; the gap shows up only here, after the routing is done. A rule that names the net
only against a few neighbours (`A.NetName == 'HV' && B.NetName == 'X'`) does not count: it leaves
every other neighbour open (LEARNINGS 2026-07-30, 1785).

## Is it real?
- What is read: clearance rules with no condition (they hold every net), or whose condition is
  `A.NetName == 'N'` (or B., or both joined by `||`), optionally `&& (A.Type == 'Pad' ||
  B.Type == 'Pad')` for lands. KiCad wildcards (* ?) in the name count.
- On F.Cu and on B.Cu, the rule that holds is the LAST such rule in the file whose layer clause
  (if any) reaches that layer, as KiCad applies the last matching custom rule. So a later,
  smaller rule on the same net (or an unconditioned one) relaxes it, and a rule on `(layer F.Cu)`
  alone leaves B.Cu open. The smaller of the two layers is dru_mm.
- Not read: netclass clearances in .kicad_pro, conditions with any other term (NetClass,
  `Type == 'track'`, a footprint), even when KiCad would apply them after. A board that holds
  the net through a netclass gets this warning anyway; check the netclass figure against
  required_mm and say so in the report.

## Fix
1. Run rules_gen.py on the board: its voltage_rules write `aiee_hv_<V>v_<net>` and a `_land`
   rule for every listed net, at the right row for the coating.
2. Hand-written rule set: add one net-wide rule per net at max(track row, land row), or a track
   rule plus a pad-scoped land rule.
3. The .kicad_dru is not a fixer's file to edit - put the change in OPEN.

## Verify
```
bin/pcb-flow check_creepage --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1585; LEARNINGS 2026-07-30 [kicad_dru][check_creepage][safety] (1785)
- check_creepage.py `parse_net_scope`, `unruled_nets`; rules_gen.py `voltage_rules`
