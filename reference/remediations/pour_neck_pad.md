# pour_neck_pad

A power pour necks down on its way from its vias to a pad that carries the rail (the inductor, FET
or connector it feeds), narrower than the IPC-2152 width for the current. One warning per
(net, layer), at the neck.

- Emitted by: scripts/check_current.py (`pour_pad_necks`, #1586)   Gate: verify (P8)
- Severity: warning. Fixer domain: router (as pour_neckdown).
- Fields on the violation: pos (the neck), layer, net, refs, neck_mm, required_mm, current_a,
  pads (the carrying pads the pour attaches to).

## Why it matters
`pour_neckdown` measures the pour between its vias. A pour that is wide there can still pinch to a
thin strip between keepouts or other nets just before the pad it feeds, and the whole current runs
through that strip.

## Is it real?
- The neck is measured on the filled zone. A stale fill gives a stale answer: refill and save.
- Only pads of parts that carry the rail are attachment points (see relief_on_power_pad for the
  list); capacitor pads are not.
- Not judged on a power entry whose source is inferred.
- It is judged at the rail's whole current. When a load sits before the neck, less crosses it: give
  the power entry `source_ref` and `sinks` (who feeds the rail, who draws how much, adding up to
  `current_a`). The net is then solved, and this finding goes. A place too narrow for the current
  that does cross it comes back as `pour_neckdown` with `solved: true`. When the solve can't
  judge the net, this finding stays and `solved_necks.why_not` says why.

## Fix
1. Widen the pour at the neck: move the copper or keepout that pinches it, or pull back the other
   net's clearance there.
2. Or add a track of at least required_mm alongside the neck, from the pad to the wide part of the
   pour.
3. Refill the zones and save before re-running.

## Verify
```
bin/pcb-flow check_current --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1586
- check_current.py `pour_pad_necks`, `pour_neck`, `judge_necks_solved`
