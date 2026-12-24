## 2026-12-23 [observability] No check asked for an LED
Found working #1625, 2026-12-23. Nothing told a designer that a board had no LED,
so a dead unit, an unplugged one and a hung one all looked like a working one.

Now check_observability lists every LED and what lights it (`indicators`: a rail to
ground, a GPIO, another IC's pin or a transistor, a cable to a panel) and warns
no_indicator when a board with a rail and an IC has none that lights. Run over 23
finished designs, eight have no LED: five breadboard modules, an RF power stage, an
audio amplifier and an LED driver board. On six outside boards the first draft was
wrong twice: one names its LED `status_led1`, and one has its LEDs on a keypad at
the end of a ribbon. Both count now.

Lesson: find a part by its value and footprint as well as its refdes letter; an
outside board names its parts its own way.

Triage: now L1 | target L1 | owner scripts/check_observability.py | status done | note tests/test_first_spin.py
