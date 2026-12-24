## 2026-12-23 [straps][dfm][check] The chip ran on its own defaults

A power bank's USB-PD controller loads its settings from an EEPROM. Its two
strap dividers picked the one start-up mode the datasheet rules out with an
EEPROM. Its charger had 10 mOhm sense resistors where the register assumes
5 mOhm from power-on, so every current limit was off by two until firmware
wrote one bit. A sensor beside them had 0.4 mm tracks run into 0.2 mm pads.
All three passed every gate (#1659).

Lesson: a chip acts on its power-on state before anything can change it, so
the board has to be right for that state, not only for the one firmware sets
later. Those defaults are in the datasheet's tables; a table can hold them
and a check can compare them.

`check_straps` decodes a TPS25750 or TPS25751's two dividers and compares the
mode with the parts on its buses, and compares a BQ257xx charger's sense
resistors with its register default. `dfm_check` names a track over 1.2 times
the pad it runs into, on parts of 0.5 mm pitch or finer.

Triage: now L2 | target L2 | owner scripts/check_straps.py | status done | note tests/test_power_on.py and tests/test_wide_track.py; mutants pd-strap-eeprom, pd-strap-unlisted and sense-default
