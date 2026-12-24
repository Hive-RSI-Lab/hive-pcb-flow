# Holdout round 4 (sealed, scorers only)

Rule builders: stop here. This file names the round's defects, and
a rule written after reading it is no longer tested by the round.
Written by `bin/pcb-flow errata_corpus table` from
`holdout/round-4.yaml`.

### zxms: rev.A1 -> rev.A2

[https://github.com/UzixLS/zx-multisound](https://github.com/UzixLS/zx-multisound) at `d7f3ac293724`, MIT; errata `https://github.com/UzixLS/zx-multisound/blob/d7f3ac293724e1b69cbe9af9894311de4e07e4d1/pcb/rev.A1/ERRATA.txt`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| zxms-1: Two resistor reference labels sit at the wrong parts on the silkscreen | 10 Silk pin labels and polarity marks | missed | missed | silk reference labels against the part they sit nearest (two resistor labels swapped) |
| zxms-2: The 3.5 mm jack footprint swaps the left and right signals | 12 Footprint geometry vs the maker's drawing | missed | missed | a jack footprint's tip/ring pads against the part's drawing (left and right swapped) |
| zxms-3: A single buffer is the LVC part where the AHCT one is needed | 15 I/O supply domain vs the bus level | missed | missed | a buffer's logic family against the input threshold the 5 V bus it drives needs (LVC where AHCT is needed) |
| zxms-4: The CPU's clock comes straight from a 3.3 V CPLD though the CPU needs a 5 V swing | 15 I/O supply domain vs the bus level | missed | missed | a clock net's driver swing against the receiver's VIH (3.3 V CPLD clock into a 5 V Z80 with no buffer) |

### sz512x: rev.A -> rev.A1

[https://github.com/UzixLS/zx-sizif-512-ext](https://github.com/UzixLS/zx-sizif-512-ext) at `3083dcbbc157`, MIT; errata `https://github.com/UzixLS/zx-sizif-512-ext/blob/3083dcbbc1578d26cb1e1ea08bd2bad61be581a8/pcb/rev.A/ERRATA.txt`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| sz512x-1: The MIDI input goes to the wrong pin of its IC | 6 Pin function on the wrong net | missed | missed | a named signal against the pin function of the IC pin it lands on (MIDI_IN on the wrong pin of U4) |
| sz512x-2: Three signal pairs of the edge bus connector are swapped | 2 Connector mechanics vs the mate | missed | missed | an edge bus connector's pinout against the bus standard (three signal pairs swapped on the ZX bus) |
| sz512x-3: Three IC pins are tied together where they should not be | 8 Wiring against design intent | missed | missed | pins of different functions merged on one net (U5.4, U10.4 and U7.28 tied) |

### m1010: rev.A -> rev.A1

[https://github.com/UzixLS/mist1010-board](https://github.com/UzixLS/mist1010-board) at `803038f2f173`, MIT; errata `https://github.com/UzixLS/mist1010-board/blob/803038f2f173a9b4bd2cf95c222a2d7754514df9/pcb/rev.A/ERRATA.txt`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| m1010-1: The VGA DAC resistor ladder has its values in reverse bit order | new class: component value (a part's value on the schematic wrong for its circuit) | missed | missed | an R-2R / binary-weighted DAC ladder's values against bit order (VGA ladder reversed) |
| m1010-2: The USB data pair is swapped | 8 Wiring against design intent | missed | missed | USB D+/D- net names against the connector and MCU pin functions (swapped pair) |
| m1010-3: A resistor sits on the wrong line of a differential pair | 8 Wiring against design intent | missed | missed | a differential pair's termination parts against the line they belong to (R49 on the wrong side) |
| m1010-4: Edge connectors are placed too far in from the board edge | 2 Connector mechanics vs the mate | missed | missed | an edge connector's body overhang against the board outline (USB, VGA and jack set too deep) |

### zu1010: rev.A -> rev.A1

[https://github.com/UzixLS/zxuno1010-board](https://github.com/UzixLS/zxuno1010-board) at `52e999df54f7`, MIT; errata `https://github.com/UzixLS/zxuno1010-board/blob/52e999df54f739c2ad7bc67821f91be7e5371dc4/pcb/rev.A/ERRATA.txt`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| zu1010-1: A pull-down resistor should be a 0 ohm link | new class: component value (a part's value on the schematic wrong for its circuit) | missed | missed | a part's value against the circuit role its net names imply (a pull-down that must be a 0 ohm link) |
| zu1010-2: A capacitor has the wrong value | new class: component value (a part's value on the schematic wrong for its circuit) | missed | missed | a capacitor value against its datasheet role (C13 at 4.3 pF) |
| zu1010-3: The SD activity LED lights the wrong way round | 14 Active-low polarity across a connection | missed | missed | an LED's sense against the active level of the signal that drives it (SD activity LED inverted) |

### a2keatx: Rev2.2 -> Rev3.1

[https://github.com/jasonsbeer/Amiga-2000-EATX](https://github.com/jasonsbeer/Amiga-2000-EATX) at `5f657f1219bb` (rev A), `c801c746a1ee` (rev B), GPL-3.0; errata `https://github.com/jasonsbeer/Amiga-2000-EATX/issues/`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| a2keatx-1: A clock-select input has no pull-up, so the mux can pick an absent clock | 7 Datasheet application circuit | missed | missed | a mux select input with no pull, left to float when its source is absent (74HC258 XCLKEN) |
| a2keatx-2: A 3.3 V pin of the ATX connector feeds the oscillator alone, so a 20-pin supply leaves it unpowered | 2 Connector mechanics vs the mate | missed | missed | every supply pin of a power connector used, against the connector's pinout (ATX +3.3 V pins) |
| a2keatx-3: A capacitor's silkscreen value is wrong | 10 Silk pin labels and polarity marks | missed | missed | the silk value text against the part's Value field (1000 pF printed for 0.1 uF) |
| a2keatx-4: Bus termination sits on the wrong expansion bus pin | 8 Wiring against design intent | missed | missed | bus termination placed against the bus spec's terminated lines (wrong expansion pin terminated) |
| a2keatx-5: A negative-rail electrolytic's silkscreen polarity mark is reversed | 10 Silk pin labels and polarity marks | caught | caught (not run here) (`netlist_audit` polarized_cap_reverse) | Caught blind with the flow at 82d2076: netlist_audit sees C408's + terminal on -12V, reverse biased at DC; gone on rev B. |

### pxls: v1.0 -> v1.1

[https://github.com/VasilKalchev/PXLstick](https://github.com/VasilKalchev/PXLstick) at `090617e2c158` (rev A), `111df83868c1` (rev B), MIT; errata `https://github.com/VasilKalchev/PXLstick/blob/111df83868c18220f32e8118aa7da31d36e412ee/doc/releaselog.md`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| pxls-1: The module's enable pin has no pull-up | 7 Datasheet application circuit | missed | missed | a module's EN/reset pin with no pull-up from its datasheet (ESP32 EN) |
| pxls-2: A touch pad is on the module's boot pin | 13 Boot straps on modules | missed | missed | a touch or user input on a module boot strap pin (GPIO0) |
| pxls-3: The wire holes are too small for the wire | 12 Footprint geometry vs the maker's drawing | missed | missed | a wire hole's drill against the wire gauge it takes |
| pxls-4: Silkscreen mode icons don't match what the control does | 10 Silk pin labels and polarity marks | not_static | not_static | Not static: the fault is in what the part does for the user, not in anything the schematic or board files state. |

### kbnano: revB -> revC

[https://github.com/andykarpov/karabas-nano](https://github.com/andykarpov/karabas-nano) at `0ba10ccf7cb8`, WTFPL; errata `https://github.com/andykarpov/karabas-nano/blob/0ba10ccf7cb8c6738f6162daa09cbc4a83c4de52/ERRATA_revB.md`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| kbnano-1: The CPU footprint is a 10x10 mm QFP but the part is 12x12 mm | 1 Footprint vs the part's package | missed | missed | a QFP footprint's body size against the part's package (10x10 footprint for a 12x12 Z80) |
| kbnano-2: A 28 MHz oscillator built on an HC inverter barely starts; the inverter needs a faster family | new class: logic family too slow for the clock it buffers | missed | missed | a logic family's propagation delay against the clock it runs (74HC04 oscillator at 28 MHz) |
| kbnano-3: A reset-timing capacitor has no discharge resistor in parallel | 7 Datasheet application circuit | missed | missed | a reset-timing RC with no discharge path (C14 with no parallel resistor) |
| kbnano-4: The NMI button drives the CPU directly instead of going through the logic that debounces and gates it | 8 Wiring against design intent | not_static | not_static | Not static: the fault is in what the part does for the user, not in anything the schematic or board files state. |

### kbgo: revA -> revB

[https://github.com/andykarpov/karabas-go-pcb](https://github.com/andykarpov/karabas-go-pcb) at `fb92bec936d7` (rev A), `77d4afaca4e1` (rev B), CC-BY-NC-SA-4.0; errata `https://github.com/andykarpov/karabas-go-pcb/blob/77d4afaca4e1833e7ec46f65d08a55f2d447bb2f/Errata-revA.txt`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| kbgo-1: The MCU's regulator input pin is left unconnected | 7 Datasheet application circuit | missed | missed | an MCU's regulator / supply input pins left unconnected against its datasheet (RP2040 pin 44) |
| kbgo-2: The MCU's SPI net names don't match the pins' SPI functions | 6 Pin function on the wrong net | missed | missed | SPI net names against the MCU pin's SPI function (RP2040 SPI signals mislabelled) |
| kbgo-3: The video encoder's COMP capacitor goes to ground instead of the supply | 7 Datasheet application circuit | missed | missed | a COMP / reference pin's capacitor return against the datasheet (ADV725 COMP to GND, not VAA) |
| kbgo-4: A capacitor is 1000x too small | new class: component value (a part's value on the schematic wrong for its circuit) | missed | missed | a capacitor value against its datasheet role (C38 2.2 nF for 2.2 uF) |
| kbgo-5: Two bus buffers have their direction pins tied the wrong way | 9 Shared-bus drivers | missed | missed | a bus transceiver's DIR pin against which side drives (U13, U14 tied the wrong way) |

### kbmini: revG2 -> rev.G3

[https://github.com/andykarpov/karabas-mini-pcb](https://github.com/andykarpov/karabas-mini-pcb) at `b67b4183a7f6` (rev A), `4f4a1a26c3f9` (rev B), CC-BY-NC-SA-4.0; errata `https://github.com/andykarpov/karabas-mini-pcb/blob/4f4a1a26c3f91b0711f3d07508ea49e8905753d1/Errata-revG2.txt`. Holdout round 4, swept blind with pcb-flow `82d207666bdf` on 2026-12-10.

| defect | class | blind sweep | pcb-flow on rev A | follow-up |
|---|---|---|---|---|
| kbmini-1: The SDRAM chip select is on an FPGA pin the cores use as the config flash select | 6 Pin function on the wrong net | missed | missed | an FPGA pin's role against the pin the cores use for it (SDRAM CS on the config flash CS pin) |
