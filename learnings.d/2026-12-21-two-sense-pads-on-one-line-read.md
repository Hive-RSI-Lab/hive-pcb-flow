## 2026-12-21 [kelvin][sense] Two sense pads on one line read as a tap off the pad
A buck's feedback divider top and its feed-forward capacitor, both declared
in `sense_pads` with the same tap, were drawn as one thin line: tap pad,
capacitor, resistor. check_kelvin called the first pad it met power copper, so
both lines failed as sense_tap_off_pad, and sense_mark refused to mark them.
The same happened to a power monitor's VBUS pin strapped to IN-. The only
ways past the gate were two parallel lines or a waiver.

Now keys that name the same tap are one line and the walk goes on through
their pads (line_mates); a monitor's own VBUS pin on the IN- net counts as
part of the line too. A pad that is not declared is still a join, and so is a
pour a declared pad sits in.

Lesson: judge a sense line by the load current its pads draw, not by whether
it touches a pad.

Triage: now L2 | target L2 | owner scripts/check_kelvin.py | status done | note tests/test_kelvin.py test_two_sense_pads_sharing_a_line_*, test_an_undeclared_pad_*, test_a_mate_sitting_in_a_pour_*, test_monitor_bus_pin_*, test_another_pin_strapped_*
