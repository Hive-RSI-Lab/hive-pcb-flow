## 2026-12-26 [pcb][checks] A part with no 3D model still has a drawn outline

check_body_clash skipped every part with no readable 3D model. On a finished
board that was 11 parts, both converters and six connectors among them, and
three of the faults reviewers had found were at those parts. Nine of the 11
draw a closed body outline on the Fab layer, so the check now reads that as a
0.5 mm slab on the board. It finds overlaps and mounting holes, not heights. On
seven open boards it judged 54 more parts and found two clashes, both on
OtterPill: 2.54 mm pin headers placed 2.28 mm apart. When every part on those
boards was judged by its outline alone (451 parts), two pairs clashed that
their models clear, both on ESP32-EVB. So an outline clash is a reason to look
at the drawing.

Lesson: when the best source is missing, use the next one and say which it was.

Triage: now L2 | target L2 | owner scripts/check_body_clash.py | status done | note tests/test_body_clash.py
