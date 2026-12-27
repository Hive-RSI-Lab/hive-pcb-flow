## 2026-12-26 [pcb][checks] The body check read no bodies because the board names .wrl files

check_body_clash read 0 of 23 bodies on a finished board and passed it. The
board names the library's `.wrl` files; KiCad 10's library ships only `.step`
ones, and four LEDs still say `${KISYS3DMOD}`, KiCad 5's name for the library.
A missing `.wrl` is now read from the `.step` or `.stp` of its name, and that
variable points at the library too. On seven open boards five went from 0
bodies to 23-75, one from 11 to 88 and one stayed at 146. The one new error
there is real by the check's rule: pico-ice's R14 stands 2.42 mm from the
middle of hole H1, which wants 2.45.

Lesson: a check that judged nothing looks like a check that found nothing.
Read its count of what it judged before believing its pass.

Triage: now L2 | target L2 | owner scripts/check_body_clash.py | status done | note tests/test_body_clash.py
