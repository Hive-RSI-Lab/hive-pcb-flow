## 2026-12-18 [sim] A feed stitch post on a pair's partner line shorts every feed
Found on the optics-lite QSFP-DD band solve, 2026-12-18. emboard.deck
stitched to the reference plane every other net that crosses a port's edge
on the port's layer and is wider than 0.2 mm, as if it were the coplanar
ground. A differential pair's partner (0.2718 mm wide, 0.4718 mm pitch) and
the next lane's lines pass that test, and their width is under the 0.8 mm
post offset, so the posts landed on the line centres. With 12 ports at one
edge every feed carried two posts shorting it to In1: V/I on the feed read
15-21 ohm on a 57 ohm line, a terminated line read S11 near -1 at 2 GHz,
and the termination probe saw a sixth of the incident wave. On the b34
deck 52 of 84 feed posts sat on signal lines.

Now only nets that are no port's net get feed posts, so a pair's partner
and other ports' lines are left open; GND pads and pours keep theirs. A
non-port signal net crossing a port edge is still stitched; give it a port
or keep it off the edge.

Lesson: a "ground" picked by shape (wide copper beside the line) also picks
signals in a multi-port study. A check that a terminated line reads its
own Z0 on the feed (V/I) catches a feed short before a day of runs.

Triage: now L2 | target L2 | owner scripts/lib/emboard.py | status done | note tests/test_emboard.py::test_no_stitch_post_lands_on_another_ports_line
