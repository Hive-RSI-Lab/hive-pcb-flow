# clock_source_absent

The firmware, or constraints `mcu_clocks`, runs a microcontroller from an external clock, and the pin
that clock comes in on reaches no crystal, resonator or oscillator. An error (#1643): the part waits
for a clock that never starts, so it hangs at boot, or it falls back to the internal one and the RTC,
USB, CAN or radio is off frequency or dead.

- Emitted by: scripts/check_fw.py (kind="clock_source_absent", error, one per part and clock; the rule
  is scripts/lib/mcu_clocks.py)   Gate: verify (P8, via verify_all.py) and `check_fw --board`.
- Fields: refs (the MCU), net, pin, clock (`hse` high-speed, `lse` 32.768 kHz), mode (`crystal` or
  `bypass`), selected_by (the file and line, or the constraints entry, that picks the clock).
- The input pin comes from `oscillators` in reference/mcu_pins.yaml. From it the search passes series
  resistors up to 10 kohm, capacitors, inductors, beads and jumpers, and stops at a ground or supply.
- A part marked do-not-populate does not count; the message names it.
- Fact `clocks` lists every clock judged and the part it comes from. A selection that can't be placed
  (inside an #if, or with none or several parts of its family on the board) is in `not_judged`.

## Is it real?
Open the file and line in selected_by: is it built for this board, and does it turn the external clock
on? Then look at the pin in the schematic. A clock that arrives over a connector or from another chip
is `bypass`, not a crystal: the firmware should say so too (HSEBYP or LSEBYP on an STM32), since crystal
mode drives the pin.

## Fix ladder (cheapest first)
1. The firmware does not need it: run from the internal oscillator, and check that its accuracy is
   enough (USB, CAN and long UART runs often need a crystal; an RTC drifts minutes a day without one).
2. The selection is wrong for this board: correct the firmware, or state the truth in constraints
   `mcu_clocks` (`mode: bypass` or `internal`), which overrides what the firmware folder says.
3. The crystal is on the board but marked not fitted: fit it with its load capacitors.
4. Add the crystal, its two load capacitors and any series resistor at the oscillator pins, close to
   the MCU. If the pin is already used for something else, that signal has to move.

## Do not
- Do not set `mode: internal` to silence it while the firmware still turns the clock on.
- Do not wire a clock output to the pin and leave the firmware in crystal mode.

## Verify
```
bin/pcb-flow check_fw --pcb <ws>/kicad/<board>.kicad_pcb --constraints <ws>/kicad/constraints.json
```
