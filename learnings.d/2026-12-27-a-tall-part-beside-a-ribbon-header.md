## 2026-12-27 [pcb][check_mating] A tall part beside a ribbon header passed because nothing knew its height

A synth power board had a converter brick 0.48 mm from its Eurorack power
header. A reviewer marked it down: no finger fits beside the plug. check_mating
has that rule and said nothing, for two reasons. `Eurorack_Power_2x8_Shrouded_Lock`
matched no family, and the brick's footprint has no 3D model and no height in
its name. The report did list the brick under `height_unknown`, deep in one
connector's facts, where nobody reads.

Now a shrouded or Eurorack power header is a box header. A part's height comes
from its extraction (`mechanical.height.max_mm`) first, then its LCSC
attribute, the footprint or model name, and the 3D model. A part in the finger
room with no height is in `not_judged` with the connector it stands beside.

On 33 of our boards this gave no new finding and no lost one, and eight parts on
five boards are now named as not checked. One is a heatsink.

Lesson: when a check skips a part for want of a figure, say so where the
skipped parts are read, and give the figure a field in the part's file.

Triage: now L2 | target L2 | owner scripts/lib/matinglib.py | status done | note tests/test_mating.py
