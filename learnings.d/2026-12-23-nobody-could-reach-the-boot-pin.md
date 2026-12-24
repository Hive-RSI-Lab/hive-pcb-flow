## 2026-12-23 [straps][bringup][check] Nobody could reach the boot pin

An MCU board can pass every strap check and still have no way back from bad
firmware: the boot pin sits on its pull-up, the reset pin on its RC, and
neither meets a button, a header or a test point. The first image that hangs
early then needs a soldering iron on a 0.5 mm pin (#1633). Run over our own
boards, two with an STM32F103 had only a capacitor on NRST.

Lesson: judge a strap twice, once for the level it has at power-on and once
for whether a person can change it. A chip's own USB doesn't settle it: on an
ESP32-C3 or -S3 the running firmware can take that port away, and the way
back is the boot pin held low through a reset.

`check_straps` warns `boot_entry_unreachable` and `reset_unreachable` from the
`way_in` pins each family has in `reference/reset_states.yaml`. A switch,
jumper, connector, test point, DTR/RTS circuit or another MCU counts, on the
net or one resistor or diode away. A reachable debug port counts for the boot
pin only.

Triage: now L2 | target L2 | owner scripts/check_straps.py | status done | note tests/test_way_in.py; mutants boot-entry-unreachable and reset-unreachable
