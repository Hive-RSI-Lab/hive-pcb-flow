## 2026-12-21 [protection][review][netlist] Two part-order faults at a connector cost a review round each
Found timing bench runs, 2026-12-21. An ntc_front run spent 5.8 minutes
and a usbc_ldo run 10.45 minutes fixing and re-reviewing a fault the first
schematic review found: a 4.7 uF filter capacitor straight on the pin to a
host's ADC, and an SMF6.0A TVS between the USB connector and the input
fuse. ERC and netlist_audit were green on both, and no existing rule
covered either. The USB PD reference states TVS first, which is right
only where a controller is fed ahead of the fuse.

Now netlist_audit warns clamp_before_fuse and cap_on_analog_pin
(lib/rail_order.py), the architect brief states both orders, and the
schematic agent fixes each warning before it returns the sheet. A PD sink,
an output port and an ESD array are left alone.

Lesson: a rule taken from one class of board needs its scope written
beside it, or agents apply it to the neighbouring class.

Triage: now L2 | target L2 | owner scripts/lib/rail_order.py | status done | note tests/test_rail_order.py (both bench netlists flag before the fix and pass after; one mutant per kind)
