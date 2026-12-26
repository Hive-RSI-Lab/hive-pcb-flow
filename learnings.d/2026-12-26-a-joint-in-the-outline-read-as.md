## 2026-12-26 [fab][cpl] A joint in the outline read as a second pin 1 mark

coil-driver's two MSOP-8s failed `cpl_silk_mark` with their dots at pin 1.
EasyEDA's outline turns two corners with a 0.03 mm diagonal, drawn 0.25 mm
wide, and one is at pin 8. `silk_mark` took any 45 degree line up to 3 mm for a
chamfer, with no lower limit. A diagonal must now be longer than its line width,
or it prints as a square corner.

Lesson: a size test for a drawn shape needs a lower limit too, and the pen's
own width is one.

Triage: now L2 | target L2 | owner scripts/cpl_verify.py | status done | note tests/test_cpl_verify.py::test_an_outlines_joint_is_not_a_mark
