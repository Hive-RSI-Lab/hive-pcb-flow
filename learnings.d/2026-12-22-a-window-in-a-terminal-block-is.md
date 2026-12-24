## 2026-12-22 [footprint][mating][review] A window in a terminal block is not a wire entry
Found while placing a WJ500V-5.08-2P (#2044), 2026-12-22. An earlier lesson
said this block's library footprint prints its wire arrows on the wrong face,
because the 3D model has openings on the other one. The mating table was
changed to match (#1591). Boards with the block facing the edge were then
warned, and a board with its back to the edge passed.

The face was never measured, only looked at. A straight line through the
vendor's model, at wire height and in line with a pin, runs 8.4 mm in from
local -y. From local +y it stops on metal after 0.8 mm. The openings on +y
are windows onto the back of the clamp. The library arrows, on -y, were right
all along.

KF301-5.0 and DB128V-5.08 went through the same test. Both take a wire only
from local +y (6.8 and 9.8 mm), as their rows say.

The bb-adc board has this block turned round, with its arrows moved by hand
to agree, on the strength of the old reading. Look at J1 before that board is
made again.

Lesson: to find which face takes the wire, measure how far a wire gets in.
Do not judge it from a hole in a render. When the model and the library's
print seem to disagree, measure before moving either.

Triage: now L2 | target L2 | owner reference/connector_mating.yaml | status done | note tests/test_mating.py (test_wj500v_mouth_is_minus_y_where_its_silk_arrows_are); replaces LEARNINGS.md:6388
