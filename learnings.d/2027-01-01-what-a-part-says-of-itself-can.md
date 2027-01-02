## 2027-01-01 [parts] What a part says of itself can be wrong for its place
Two planted faults passed every check. C4 sits on 12 V and its `Rating` field was changed
from 25V to 6.3V; `check_ratings` read a maker's voltage code and the Value field, never
that one. J8 was swapped for a plain two-row pin header under the old footprint name,
where the brief asks for "two 16-pin keyed ribbon headers (J7, J8)". Same pads, same
nets, and the plug also goes in turned round, which puts +12 V on ground.

`check_ratings` now holds such a field against the volts across the part, also when a
datasheet gives more. `check_brief` holds each header the brief calls keyed to its
drawing: a wall stands more than a pitch past the last pin, bare pins end half a pitch
past it. All 117 IDC headers in KiCad's library read as walled, and no plain two-row pin
header does. Neither rule speaks on 469 boards.

Lesson: a footprint's name is what someone called it. Read the drawing and the part
number before you believe it.

Triage: now L2 | target L2 | owner scripts/lib/brief_keyed.py | status done | note tests/test_brief_keyed.py
