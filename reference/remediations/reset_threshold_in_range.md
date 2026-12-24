# reset_threshold_in_range

A part's reset, brown-out or undervoltage threshold can sit at or above the lowest voltage its
supply rail can have. An error (#1628): a board with a high threshold and a low rail never leaves
reset, or shuts down at random, while its neighbours from the same batch work.
A supervisor that can hold reset up to 3.15 V does this on a 3.3 V rail that can sit at 3.13 V.

- Emitted by: scripts/check_rail_budget.py (kind="reset_threshold_in_range", error, one per part and
  supply net)   Gate: verify (P8, via verify_all.py).
- Fields: refs, net, reset_max_v (the threshold's highest), rail_low_v (the rail's lowest), basis
  ("low" = a stated or worked-out low limit, "nominal" = none is known, so the true rail is lower).
- The threshold is constraints `rail_budget.loads.<ref>.reset_max_v`, else the extraction's `uvlo`
  entry, else an abs_max row in volts that names the threshold. The message says which.
- The rail's lowest is the lower of constraints `voltages[].min` and the budget's source low limit
  less its known series drops.
- Fact `resets` in `checked` lists every part judged. A part with selectable levels is in
  `not_judged` until `reset_max_v` gives the level in use.

## Is it real?
Open the part's electrical characteristics: the MAX column of the rising (release) threshold, over
temperature, for the exact suffix on the BOM or the level the firmware sets. Then the regulator's
minimum output over load and temperature, less the drop to the part. If the maximum threshold is
under that, correct the record; if not, it is real however many boards have started on the bench.

## Fix ladder (cheapest first)
1. Pick a lower brown-out level in firmware or option bytes, and state it as `reset_max_v`. Keep it
   above the lowest voltage at which the part still works at its clock speed.
2. The same supervisor with the next lower threshold suffix (same footprint). Check that it still
   trips before the parts it guards leave their own supply range.
3. A regulator with a tighter tolerance, or a slightly higher output, inside every load's maximum.
4. Less drop between regulator and part: a lower-DCR bead, wider copper.

## Do not
- Do not enter the typical threshold as `reset_max_v`: half the parts are above it.
- Do not raise `voltages[].min` past what the regulator guarantees.
- Do not turn the reset off to clear the finding: then nothing holds the part while its rail is low.

## Verify
```
bin/pcb-flow check_rail_budget --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
