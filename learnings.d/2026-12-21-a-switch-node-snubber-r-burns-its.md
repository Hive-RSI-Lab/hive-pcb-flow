## 2026-12-21 [converter][snubber][power] A switch-node snubber R burns its cap energy every cycle, not its DC current
Found working #1584 (item 1 of 3), 2026-12-21. A series R-C from a
converter's switch node to ground or its input dissipates about
C*Vswing^2*fsw in the R every cycle, whatever the DC netlist says, and
sim_board's resistor_overpower is DC only, so a 0603 snubber R running
at several times its rating passed every check.

Now check_converter finds each R-C chain from the switch node (either
order, the middle net holding only the pair) to ground or the input,
DNP parts included and named, and errors converter_snubber_overpower
when C*Vswing^2*fsw is over the R's rating (a Power field, a wattage in
the value, else the package) derated to constraints ambient_c. The
swing is the input maximum for a buck and Vout for a boost; with no
ambient stated it judges at 25 C and says so. A bootstrap cap is not a
snubber: its far net carries an IC pad. An unreadable C value or an
unknown rating is listed as not judged.

Lesson: a part fitted DNP is still a design choice; rate it as if fitted.

Triage: now L2 | target L2 | owner scripts/check_converter.py | status done | note tests/test_check_converter.py (snubber over rating errors; ambient derating flips a pass)
