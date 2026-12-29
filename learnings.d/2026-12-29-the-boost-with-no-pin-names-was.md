## 2026-12-29 [pcb][power] The boost with no pin names was judged as a buck

Found on PCB-0021-A. Its board file carries no pin names on U2's pads (a
TPS61023, +SYS up to +5V). A synchronous boost has no diode, so its output pin's
name was the only sign of which way it runs. With no name, check_converter fell
through to a buck from 5.25 V down to 4.4 V and passed it.
Now an IC with no pin names takes them from its verified
reference/part_pinouts.yaml row for that footprint. With no row, and a boost
block at the higher rail, the converter is not judged and the report says why.
Run on 26 boards (11 have a converter it can see), only this one changed.
Lesson: when the evidence that tells two cases apart is missing, say so. Don't
fall through to the common case.

Triage: now L2 | target L2 | owner scripts/check_current.py | status done | note tests/test_check_converter.py
