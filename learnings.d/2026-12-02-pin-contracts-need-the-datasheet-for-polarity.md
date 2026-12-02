## 2026-12-02 [eng][contracts][netlist_audit][seeded_bench] Pin contracts by name catch floating and mis-tied control pins; polarity, abs-max and internal pulls still need the datasheet
Found while building terminal contracts (eng/contracts.py, scripts/lib/pin_contracts.py, netlist_audit rule 38) and the seeded-bug bench (eng/mutation.py, scripts/seeded_bench.py), D5, 2026-12-02.
Datasheets state the same needs for a control pin of a given name over and
over (an active-low reset must sit high, an enable must not float, a strap
needs a defined level), so a contract keyed on the pin name catches most
of the seeded floating and mis-pulled pins without the part's own datasheet:
catch rate 154 -> 191 of 499 seeded bugs on the 31 training boards, false
findings 128 -> 128 on the same triage. What needed judgement:

1. Which net is a rail. A pull to a net named only by an IC's VDD pin
   (typed passive, the decoupled net of a USB bridge) is a pull up; a diode-OR
   into an enable (a power latch) means the pin has no static level of its
   own. Both were false findings until the graph knew them.
2. Which part is the edge of the board. A bus edge connector named Z401 is a
   port by its footprint, not its refdes letter; without that, a chip select
   driven from the bus reads as pulled low.
3. Which mutants are equivalent. A reset pull removed from an MCU with an
   internal pull-up (an STM32 NRST) changes nothing: the bench counts it as
   seeded, the checker rightly stays quiet. The bench's catch rate is a floor.
4. Which direction a UART line runs. Net names (TX, RX, CONSOLE_RX) are
   written from either end; a GPIO TX/RX swap is only checkable from the MCU's
   pin table (mcu_pins) or the connector's pinout.

The model reviews every pin finding and may overrule it with a reason (the
schematic-reviewer brief says so): a contract says what datasheets usually
require, not what this one does.

Where else it applies: any connection graph with typed terminals - RTL lint
(an input port nothing drives), hydraulics (a pilot line with no defined
pressure, a check valve across supply and tank), deployment graphs (a
service whose dependency is not wired). eng/tests/test_contracts.py carries
those. The seeded bench's shape (plant a known fault into a clean artifact,
count catches, count findings on the clean one) is eng/mutation.py's and fits
any checker.

What was missing: per-pin polarity and internal pulls for strap and reset
pins (pin_states rows cover a fraction of the parts on the boards), abs-max
per pin for the supply-overvoltage class (RailUp needs it), and UART tables
for the MCUs. The bench's operators and the contracts share pin-name
regexes, so part of the gain mirrors the bench; the errata holdout is the
honest measure.

Triage: now L2 | target L2 | owner scripts/lib/pin_contracts.py | status done | note contracts, port/rail/diode-OR handling and the bench are coded and tested (tests/test_pin_contracts.py, eng/tests); datasheet-sourced polarity, internal pulls and per-pin abs-max are the open follow-up via datasheet-extractor and part_rows
