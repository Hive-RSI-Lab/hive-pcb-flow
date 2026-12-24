## 2026-12-23 [esd][check] The header was cleared by its footprint name

A sensor board had one bare 2.54 mm header with I2C, ALERT and a "3V3 out"
pin. The signals ran straight to the sensor with no clamp, and the 3V3 pin
was the bare output of an LDO that takes only a little reverse current.
`check_esd` said there was nothing to judge, because pin headers count as
internal, and `check_backfeed` looks only at rails on the board, not at a
host on the far end of the cable (#1659).

Lesson: a footprint name says what a connector is, not where its cable goes.
Clearing a whole family to stop false errors also clears the one header a
person plugs in by hand; say it once, as a warning, and let the constraints
say it stays inside.

`check_esd` now gives one `esd_header_unclamped` warning per header, and
`check_backfeed` a `regulator_output_on_connector` warning. Programming
headers, headers over 10 pins, flat ribbons and power-only outputs are named,
not judged.

Triage: now L2 | target L2 | owner scripts/check_esd.py | status done | note tests/test_check_esd.py and tests/test_check_backfeed.py; mutants esd-header-unclamped and regulator-output-on-header
