## 2026-12-24 [netconn][check_diffpair] A via in the middle of a trace was read as not connected
A USB pair on a new board failed with 15.45 mm of skew. KiCad called the net
wired. One of the four plug pads was fed by a via that sat halfway along a
single long trace, and netconn joined a via to a trace only at the trace's ends.
The pad read as unreachable, so total copper stood in for the path length. The
true skew was 2.27 mm.

KiCad joins a via to a trace wherever their copper overlaps (measured with
KiCad 10.0.6: seven offsets from 0 to 0.4 mm, all joined). `netconn.build` can
now cut a trace at such a via (`cut_vias=True`). The checks that measure a path
ask for it. The ones that name or delete whole traces do not, because the pieces
are not the board's own traces.

Of 35 board files here, 10 have such vias and 9 of those have constraints. Run
before and after, no finding changed. Two reports did: a USB pair that was "not
judged" is now measured (0.30 mm), and an SPI net grew from 24.0 to 40.3 mm.

Lesson: when a check calls a net open and KiCad calls it wired, fix the check's
picture of the board before touching the board.

Triage: now L2 | target L2 | owner scripts/lib/netconn.py | status done | note tests/test_t2_diffpair.py holds a via on a trace body, a via at a trace end and a via that misses the layer
