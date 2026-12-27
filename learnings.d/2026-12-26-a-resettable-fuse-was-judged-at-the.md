## 2026-12-26 [parts, thermal] A resettable fuse was judged at the room's air, not beside its warm diode

Two reviewers of a small power supply said its input diode warms the resettable
fuse next to it. check_ratings passed the fuse: 1.5 A held at 23 C, 1.48 A at
25 C, against 1.34 A. The two sit 4 mm apart on one piece of copper, and the
diode's 0.5 W puts 18 C into the fuse, which then holds 1.27 A. The check now
works out that heat from the board's copper (lib/boardheat) and warns. Over the
14 boards of ours with a resettable fuse it found three more: one fuse beside a
0.5 W regulator, one beside a USB socket, one 7 mm from a series diode.

Lesson: a part whose rating falls with heat is judged at the heat where it sits.
The room's air is only the floor; add what the parts on the same copper put in.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note rating_over_current with heat_from; tests/test_check_ratings.py, tests/test_boardheat.py
