# detour_entry_stale

A constraints.json `detours_ok` entry excuses nothing: no net it names is on the board,
or none of them is long any more.

- Emitted by: scripts/check_detours.py via verify_all.py (`kind: "detour_entry_stale"`),
  severity `warning`.
- Fixer domain: router   Scripts you may use: check_detours.py
- Fields: `net` is the entry's name or glob.

## Fix ladder (cheapest first)
1. The net was renamed or its glob has a typo: correct `net`. A long net it was meant to
   cover shows up as a `trace_detour` finding in the same report.
2. The net is short now: delete the entry, so a later detour on it is caught.

## Verify
```
bin/pcb-flow check_detours --pcb boards/<ws>/kicad/<board>.kicad_pcb --out work/fix/detours.json
```

## See also
- reference/remediations/trace_detour.md
