# coff_never_trips

A constant-off-time LED driver ends each off-time when an outside resistor has charged a capacitor
on one pin (COFF) to a trip voltage. The resistor usually runs from the LED output. When a FET
across the LEDs shorts that output to dim them, that resistor pulls the pin down instead, and here
no second resistor is strong enough to take the pin over its trip voltage. Every off-time then runs
to the driver's longest: ripple is not held and dimming is not linear. An error (#1595).

- Emitted by: scripts/check_ratings.py (kind="coff_never_trips", error, one per off-time pin)
  Gate: verify (P8, via verify_all.py).
- Fields: refs, net, pin, settles_v (the highest the pin gets), limit_v (the trip voltage's maximum),
  parts (the resistors and diodes counted), rating (where the trip voltage came from).
- The trip voltage is the extraction's `off_timer` ({pins, trip_max_v, supply_pins, supply_min_v,
  source}). `supply_pins` with `supply_min_v` is the driver's own supply output, which may feed the
  second resistor.
- Worst corner: resistors at their tolerance, a supply at its lowest stated voltage (its nominal when
  none is stated, and the finding says so), 0.7 V for each diode, the shorted output at 0 V. The pin's
  own leakage is not counted, nor the FET's own drop, which adds a little (0.1 V at 0.3 A through
  0.38 ohm) and goes away as the LED current is turned down.
- Fact `off_timers` lists each pin judged. `ok` is null when no fitted FET shorts the output. A driver
  with no `off_timer`, a FET whose gate pin is not known, and a zener, LED or three-pad part on the
  pin's network are named in `not_judged`.

## Is it real?
Open the schematic at the pin and find what charges it with the LEDs shorted. Then find the FET named
in the finding: one that only opens on a fault, and is never used to dim, still leaves the driver at
its longest off-time for as long as it is on.

## Fix ladder (cheapest first)
1. Add a second resistor from the driver's own supply pin (VCC on a TPS92515) to the off-time pin. Two
   resistors make a divider while the output is shorted: size it to clear `limit_v` with the supply at
   its lowest. Recheck the off-time with the LEDs lit, the second resistor shortens it.
2. The second resistor from another supply, with a small diode in series with each resistor so neither
   source feeds the other (the LM3409 datasheet's circuit). Check that supply is off when the driver is,
   or that the pin may be driven unpowered: the TPS92515 has a diode inside from COFF to VCC.
3. Dim with the driver's own PWM or enable input and take the FET out.

## Do not
- Do not enter the typical trip voltage as `trip_max_v`: use the table's maximum.
- Do not lower the first resistor to fix this. It runs from the shorted output and pulls the pin down.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
