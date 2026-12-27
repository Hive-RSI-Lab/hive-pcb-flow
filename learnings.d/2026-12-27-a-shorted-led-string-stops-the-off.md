## 2026-12-27 [pcb][led-driver] A shorted LED string stops the off-timer
#1595 item 1. The first PAR light dimmed each colour with a FET across its LEDs.
The driver times its off-time by charging a capacitor from the LED output, and with
the FET on that output is near 0 V. A second resistor from the driver's own supply
was there for this, 47k, sized as if it charged the capacitor alone. With the 10k to
the shorted output it is a divider that stops at 0.98 V, under the 1.00 V trip, so
every off-time would have run to 230 us instead of 5. Review found it; 30k fixed it.

check_ratings now errors `coff_never_trips` when a FET shorts the output and what
is left can't take the pin over the trip voltage's maximum, with resistors and
supplies at their worst.

Lesson: a resistor to a shorted net still pulls. Solve the pin with every resistor on it.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_1595.py, mutant coff-never-trips
