## 2026-12-30 [routing] The long net's short way was full of other nets' track
check_detours named six bad nets on a switch board, and route_improve cleared
none of them. Its rounds move one net at a time and take every other net's
track as a wall, so a net whose short way is full can't get it, however many
rounds run.

route_detours.py moves those tracks too, all in one search. Clearing the nets
one by one was still not enough: the first one took the way the next one
needed. All the long nets with a pad in the box now go into the same search.

Trying it on a third board hung it. route_spot's C search reports a net that
ends by a via into its own plane with a flag, and the Python side never read
the flag, so the net was never joined and its loop never ended.

A second reader then found what the green tests hid: a moved net lost its
stubs, test vias, extra width and second via, and a rail known only by its name
moved like a signal. Keeping the widest track was no answer: a signal 0.1 mm
wide with a 0.7 mm piece at 0.2 mm at one pin was laid at 0.2 mm all the way,
and the bad nets of the first board stayed bad.

A third reader looked at the copper that did not move. A signal shifted across
a 4 A pour cut it to half the width it needs, with DRC clean. Counting
check_current's errors had not been enough either: a rail went from 1.0 to
0.15 mm wide while its errors went from three to one.

Lesson: when one-at-a-time repair stalls, move what is in the way in the same
search, and run a new tool on boards it was not built on. When it lifts copper, list what
that copper did besides joining pads, and write one test per item. Compare how
bad a fault is, not only how many there are.

Triage: now L2 | target L2 | owner scripts/route_detours.py | status done | note tests/test_route_detours.py (a neighbour moves, a kept one is a wall, two long nets searched together, a bad reroute is put back); tests/test_route_spot.py (a net that ends in its plane is joined)
