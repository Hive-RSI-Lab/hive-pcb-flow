## 2026-12-26 [power][check] A reversed plug was judged on its diodes alone

`check_ratings` worked out what a two-wire power connector does when it is plugged in the wrong
way round, then looked only at diodes. The regulator and the input electrolytic on the same wire
take the same reversed volts; four items of #1595 ask for them. Run over 25 boards, the
wider check names parts on five of them. Two readers under it were losing data: "VIN to RTN, min:
-0.3 V" was dropped as a characteristic because it is under a volt, and rows written
`VIN_to_PGND_max` were never tied to a pin, so one regulator had no rating checked at all. Solder
pads for the supply wires, left out of the BOM, were not looked at either.

Lesson: when a check works out a fault's volts, compare every part on those nets with them, and
list the parts it could not judge, so that a missing rating shows up as a gap in the reading.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note kind reversed_input_damage, a warning per connector; a FET fitted the wrong way round and a missing + mark at the connector are not caught
