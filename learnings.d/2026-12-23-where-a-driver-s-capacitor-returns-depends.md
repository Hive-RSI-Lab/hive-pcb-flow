## 2026-12-23 [power][check] Where a driver's capacitor returns depends on the FET it drives

An LM3409 charger had its 1 uF VCC capacitor on VIN, as the datasheet's VCC
section asks. Its P-FET has 44 nC of gate charge. Six pages later the datasheet
says that over 30 nC the capacitor goes to CSN instead, or the
gate's charging current trips the peak current comparator. The schematic
passed every gate, because the right wiring depends on another part's number
(#2126).

Lesson: when a datasheet gives a wiring rule with a condition on a neighbour
("with a FET over 30 nC"), write it down as a row: part, pin, the neighbour's
number, the limit, the wiring on each side of it, and the page. A check can
then ask both parts. A neighbour with no number on file is said out loud as
not judged.

`reference/cap_returns.yaml` holds the rows and `check_pin_caps` reads them.

Triage: now L2 | target L2 | owner scripts/check_pin_caps.py | status done | note tests/test_check_pin_caps.py; mutant vcc-cap-return
