## 2026-12-26 [pcb][si] The switch node was a pour, and the crosstalk check read its one track

check_si's crosstalk walks an aggressor's tracks. A converter's switch node is
mostly a pour, so a declared switch node whose pour ran 0.2 mm from an
amplifier's input for 40 mm gave no finding: with no track it was listed as
"not routed", and with one short track it gave nothing at all. The second
reader of a knowledge record found it by trying it on a small board. check_si
now names each analog net whose track comes within crosstalk's reach of an
aggressor's pour, with the gap and the length, under `not_judged`. It doesn't
work out the coupling.

Lesson: when a check reads one kind of copper, make it say so where the net
has another kind. A net that got half a look must not read as a clean one.

Triage: now L2 | target L2 | owner scripts/check_si.py | status done | note tests/test_check_si.py (a_pour_beside_an_analog_net_is_named)
