## 2026-12-24 [netconn][check_diffpair] A via in the middle of a trace was read as not connected
A USB pair on a new board failed with 15.45 mm of skew. KiCad called the net
wired. One of the four plug pads was fed by a via that sat halfway along a
single long trace, and netconn joined a via to a trace only at the trace's ends.
The pad read as unreachable, so total copper stood in for the path length. The
true skew was 2.27 mm.

KiCad joins a via to a trace wherever their copper overlaps. Measured with
KiCad 10.0.6 and a 0.6 mm via: joined up to 0.39 mm off the centre line of a
0.2 mm trace and 0.79 mm off a 1 mm trace, not joined at 0.41 and 0.81, both
beside the trace and at its end. `netconn.build` can now cut a trace at such a
via (`cut_vias=True`). The checks that measure a path ask for it. The ones that
name whole traces do not, because the pieces are not the board's own traces.

The pieces broke one tool in review. `route_tune` takes its paths from a check,
then removes a trace by its uuid and draws it again with bumps. A piece has the
whole trace's uuid, so the tuner deleted 40 mm and put 20 mm back. It now leaves
any trace alone that isn't one of the board's own.

Of 35 board files here, 10 have such vias and 9 of those have constraints. Run
before and after, no finding changed. Two reports did: a USB pair that was "not
judged" is now measured (0.30 mm), and an SPI net grew from 24.0 to 40.3 mm.

Lesson: before a shared reader starts to hand out made-up traces, find every tool
that edits the board from what it reads. And when a check calls a net open and KiCad calls it wired, fix the check's
picture of the board before touching the board.

Triage: now L2 | target L2 | owner scripts/lib/netconn.py | status done | note tests/test_t2_diffpair.py holds a via on a trace body, a via at a trace end, a via that misses the layer, vias at the edge of the overlap and a row of close vias; tests/test_route_tune.py and tests/test_diffpair_tune.py hold the tuner
