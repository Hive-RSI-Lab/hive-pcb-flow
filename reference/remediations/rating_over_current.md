# rating_over_current

A part carries more current than it is rated for at the board's ambient:
- a regulator or driver output pin (power_out) feeding a net whose constraints
  `power[].current_a` is above the pin's rated current (warning);
- a fuse past its rerated current I_rated x k_T (error) or past 75 % of it (warning: a fuse
  run that hard ages and opens on its own; Littelfuse 881: k_T = 0.90 at 70 C);
- a PPTC whose hold current at the ambient, Ihold(23 C) x the derating table, is under the
  current (error: it trips in normal running) or clears it by under 10 % (warning). A PPTC
  that clears both in the board's air is judged again at the air plus the heat its neighbours
  put into it through the board's copper, and under 1.1 x the current there is a warning.

- Emitted by: scripts/check_ratings.py (kind="rating_over_current")   Gate: verify (P8).
- Fixer domain: parts (cluster_violations.py).
- Fields: refs, net, limit_a (the rating at the ambient), current_a, ambient_c, and heat_from
  (each neighbour's watts and the degrees it adds) when neighbours warm the PPTC; ambient_c is
  then the warmed figure. The report's `fuses` lists every fuse and PPTC with what it was rated,
  carried and rerated to, and `heat_not_judged` when the heat could not be worked out.

## Is it real?
- The current is constraints power[].current_a on either of the part's nets: the worst-case
  continuous current, not the inrush. Check it is the current through this part.
- A branch fuse off a shared rail carries its branch, not the rail: name it in `power[].loads`
  (`"loads": {"F601": 0.5}`) on each of its nets that has a budget, at the worst-case current
  of what it feeds. A net that doesn't name the fuse counts at its whole current_a.
- The PPTC table is typical (Bourns MF-MSMF/MF-NSMF, Littelfuse PolySwitch chip devices).
  The part's own derating table wins: a waiver citing that table's figure at the ambient is
  the right answer when it holds.
- The ambient: the report's `ambient.src`. Without ambient_c it is 25 C.
- A neighbour's watts come from its constraints `thermal` entry (one with a heatsink or
  airflow is left out), else, for a diode in series with the PPTC, its parts.json forward
  voltage x the PPTC's current. That voltage is usually quoted at the diode's full current, so
  at less it reads high: take the voltage at your current from the datasheet's curve and give
  the diode a `thermal` entry with the watts. The degrees are worked out for still air
  (lib/boardheat.py), not measured, and take all the heat into the board.
- What the neighbour check does NOT see: a part with no `thermal` entry, a series diode with
  no forward voltage in parts.json, and heat on an ordinary fuse. The PPTC table stops at
  85 C, so a hotter PPTC reads as if it held its 85 C current.
- What is NOT checked: a series part in a high-current path (a 0R jumper, a ferrite bead, an
  inductor) gets no current check here: a 1 A 0402 jumper carrying 1.1 A passed. Check those
  parts' current rating by hand.

## Fix ladder (cheapest first)
1. The next current rating up in the same package (same footprint) through the part-sourcer:
   I_rated >= I_op / (0.75 x k_T) for a fuse, Ihold >= 1.1 x I_op / k(T) for a PPTC.
2. A bigger package (1206 -> 1812 PPTC) for a hold current the small one can't reach.
3. For a PPTC its neighbours warm: move it away from the part named in the message and off that
   part's copper, or use a neighbour that loses less (a lower-drop diode, an ideal diode).
4. For an output pin: a part with the current, or split the load.

## Do not
- Do not lower current_a or ambient_c in constraints.json to make it pass; other checks
  (track width, thermal) read them.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --constraints <ws>/kicad/constraints.json
```

## Sources
- docs/ingest/safety-components.md R-RAT-3 (Littelfuse Fuseology Design Guide, 881 series)
  and R-RAT-4 (Bourns Multifuse selection worksheet, Littelfuse PolySwitch selection guide).
