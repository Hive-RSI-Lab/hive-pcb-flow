# Round 4 taxonomy members (sealed, scorers only)

Rule builders: stop here. These are round 4's defects, kept out of
`docs/miss-taxonomy.md` so the round stays a blind test; a rule written
after reading them is no longer tested by it. Builders' briefs quote only
the taxonomy's Ranked table. See "A new holdout round" in
`docs/errata-corpus.md`. Unsealing the round moves these lines back.

## Since then (round 4 sweep)

The one blind catch: a2keatx-5, netlist_audit polarized_cap_reverse.
Each line's follow-up (the check that would see it) is in
`holdout/round-4.yaml`.

## 1. Footprint vs the part's package

   Round 4 (blind, all missed):
   - kbnano-1: The CPU footprint is a 10x10 mm QFP but the part is 12x12 mm

## 2. Connector mechanics vs the mate

   Round 4 (blind, all missed):
   - sz512x-2: Three signal pairs of the edge bus connector are swapped
   - m1010-4: Edge connectors are placed too far in from the board edge
   - a2keatx-2: A 3.3 V pin of the ATX connector feeds the oscillator alone, so a 20-pin supply leaves it unpowered

## 6. Pin function on the wrong net

   Round 4 (blind, all missed):
   - sz512x-1: The MIDI input goes to the wrong pin of its IC
   - kbgo-2: The MCU's SPI net names don't match the pins' SPI functions
   - kbmini-1: The SDRAM chip select is on an FPGA pin the cores use as the config flash select

## 7. Datasheet application circuit

   Round 4 (blind, all missed):
   - a2keatx-1: A clock-select input has no pull-up, so the mux can pick an absent clock
   - pxls-1: The module's enable pin has no pull-up
   - kbnano-3: A reset-timing capacitor has no discharge resistor in parallel
   - kbgo-1: The MCU's regulator input pin is left unconnected
   - kbgo-3: The video encoder's COMP capacitor goes to ground instead of the supply

## 8. Wiring against design intent

   Round 4 (blind, all missed):
   - sz512x-3: Three IC pins are tied together where they should not be
   - m1010-2: The USB data pair is swapped
   - m1010-3: A resistor sits on the wrong line of a differential pair
   - a2keatx-4: Bus termination sits on the wrong expansion bus pin

## 9. Shared-bus drivers

   Round 4 (blind, all missed):
   - kbgo-5: Two bus buffers have their direction pins tied the wrong way

## 10. Silk pin labels and polarity marks

   Round 4 (blind, all missed):
   - zxms-1: Two resistor reference labels sit at the wrong parts on the silkscreen
   - a2keatx-3: A capacitor's silkscreen value is wrong

## 12. Footprint geometry vs the maker's drawing

   Round 4 (blind, all missed):
   - zxms-2: The 3.5 mm jack footprint swaps the left and right signals
   - pxls-3: The wire holes are too small for the wire

## 13. Boot straps on modules

   Round 4 (blind, all missed):
   - pxls-2: A touch pad is on the module's boot pin

## 14. Active-low polarity across a connection

   Round 4 (blind, all missed):
   - zu1010-3: The SD activity LED lights the wrong way round

## 15. I/O supply domain vs the bus level

   Round 4 (blind, all missed):
   - zxms-3: A single buffer is the LVC part where the AHCT one is needed
   - zxms-4: The CPU's clock comes straight from a 3.3 V CPLD though the CPU needs a 5 V swing

## 16. Component value against its circuit

   Round 4 (blind, all missed):
   - m1010-1: The VGA DAC resistor ladder has its values in reverse bit order
   - zu1010-1: A pull-down resistor should be a 0 ohm link
   - zu1010-2: A capacitor has the wrong value
   - kbgo-4: A capacitor is 1000x too small

## 17. Logic family speed against the clock it runs

   Round 4 (blind, all missed):
   - kbnano-2: A 28 MHz oscillator built on an HC inverter barely starts; the inverter needs a faster family

## Not static

   Round 4:
   - pxls-4: Silkscreen mode icons don't match what the control does
   - kbnano-4: The NMI button drives the CPU directly instead of going through the logic that debounces and gates it
