## 2026-12-28 [em][openems] A trace that starts and ends on the front but runs on the back sat on the box's metal floor

`emboard.deck` picked its bottom wall and its edge lines from the layers the ports sit on. A loopback pair with every port on F.Cu
and its long run on B.Cu got `floor: pec`: the metal wall lies on the B.Cu copper and shorts the run. The run's edges also got no
"thirds" lines, the lines that hold a trace's width on the grid. Neither gave a warning. Found by reading `where.json` before a solve (optics-lite, QSFP-DD loops 6 and 8 whole); no solve was run on the shorted deck.

Now a port's net counts as signal on both outer layers. The floor is open and both sides get edge lines. Decks whose port nets stay on the
front are byte-identical. Decks with ports on both sides can change a little: read an old solve with the pcb-flow that built it.
Before a long solve, check `floor` in `where.json`.

Triage: now L2 | target L2 | owner scripts/lib/emboard.py | status done | note tests/test_emboard.py
