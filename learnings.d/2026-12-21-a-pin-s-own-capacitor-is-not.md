## 2026-12-21 [netlist_audit][decoupling][stm32] A pin's own capacitor is not the regulator's on the same rail
Issue #1616. ST's power supply scheme for the STM32F10x puts 10 nF + 1 uF
from VDDA to VSSA and says the 4.7 uF capacitor must be connected to VDD3.
A board had one 10 uF on +3V3, the regulator's output capacitor, and only
100 nF at VDD_3. Any rule that asks "is there 4.7 uF on this net" passes
that board, because the net is one node and the regulator's part answers
for the MCU's.

reference/pin_requirements.yaml has the STM32F10x rows, checked against
all 13 F10x datasheets, and two new keys. `parts: N` asks for N separate
parts with no adding up, so 10 nF + 1 uF is two parts. `own: true` counts
one part for the regulator that makes the rail, so the pin needs a second.
Of the repo's 30 netlists with an F10x, the only board that warns is
blinky2: its C5 belongs to the regulator.

What it can't see: which part sits at the pin (check_decoupling measures
that), and a regulator that is happy with 1 uF still counts as taking one
4.7 uF, so the rows are warnings.

Lesson: a capacitor on the net is not a capacitor at the pin; count who else needs one.

Triage: now L2 | target L2 | owner scripts/netlist_audit.py | status done | note tests/test_errata_corpus.py (LDO and buck rails, both symbol pin namings, own sheet, VDDA pairs, unreadable value)
