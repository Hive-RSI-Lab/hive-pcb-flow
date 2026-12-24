## 2026-12-23 [placement][check] The capacitor nobody listed was nobody's to measure

A charger was built with its driver supply's 1 uF capacitor 34 mm from the pin
that makes that supply. Strict verify and four reviews said nothing, because
`check_decoupling` measures the pairs in `decoupling.json` and this pair wasn't
in it. The same hole hid three bootstrap capacitors at 9, 10 and 19 mm on
three other built boards (#2124).

Lesson: a check that judges a hand-written list needs a second check that finds
what the list left out. A chip's own supply, bootstrap and timing pins are
found from the pin's name and from what else is on the net: if only that chip
and capacitors are on it, the chip makes the supply, and the capacitor belongs
at the pin.

`check_pin_caps` does that. An RC-filtered rail has a feeder on it and is left
alone, and so is an MCU's BOOT0, whose capacitor goes to ground.

Triage: now L2 | target L2 | owner scripts/check_pin_caps.py | status done | note tests/test_check_pin_caps.py; mutant bst-cap-far
