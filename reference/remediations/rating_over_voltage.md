# rating_over_voltage

A pin sits on a net whose voltage is above the pin's absolute-maximum rating in the part's
datasheet extraction - a 3.6 V-max MCU input on a 5 V rail, an EN pin wired straight to a
24 V input, a 6.3 V capacitor across 12 V, a chip resistor with more across it than its
limiting element voltage (an 0402 bleeder on 60 V: Umax 50 V, D/CRCW e3), a fuse or PPTC
whose voltage rating is under the rail it must hold off once it opens, a regulator with no
extraction whose input or enable pad sits above the input rating in its parts.json row (a
6 V LDO on +12V), a charge pump, ideal diode or hot-swap controller of a known family whose
input pad does the same (a TPS60403 on +12V). When the bound is relative (VDD+0.3), the message
says "input above supply": the pin sees more than its own supply allows. No DRC sees this;
it is a respin.

- Emitted by: scripts/check_ratings.py (kind="rating_over_voltage")   Gate: verify (P8, via
  verify_all.py); runs from P4 on, since it needs only the netlist and the parts dir.
- Fixer domain: schematic (cluster_violations.py).
- Also a regulator's worst case (#1595): an adjustable regulator's feedback resistors and
  reference voltage give a lowest and a highest output, and every extracted part on that rail
  is held to the highest. `scenario` names the regulator, `bound_v` has both ends. An error, or a
  warning when a trim pot sets the output or the Vref row is unverified. The same check raises
  `rating_outside_recommended` (warning) for the recommended range.
- Also a resistor from a known rail to a line nothing states (#1595): a warning over 80 % of its
  rating with the whole rail across it (`assumed_v`). Resistors under 1 kohm are left out.
- Also a fuse or a surge clamp (a varistor, a TVS) whose own field on the board ("Rating",
  "Voltage") gives less than its line, and a fuse whose Value does ("PTC 750mA 16V"): whoever
  buys by the board gets that part. A fuse is held to the larger of its two lines, a clamp to
  the volts across it. A clamp with neither a datasheet record nor a parts row gets
  `rating_outside_recommended`, a warning. Silent where the record gives no more than the field,
  as the record's figure is judged by its own rule. Volts in a clamp's Value aren't read: they
  may be those it clamps at.
- Fields: net, refs [the part], pin ("U1.10"), net_v (the rail's volts), limit_v, rating (the
  extraction row it was checked against), and in msg where the rail's volts came from
  (constraints / power_tree / regulator / net name / pull-up). Error, except a volt inferred
  through a pull-up resistor, which is a warning.

## Is it real?
- Check the rail's volts first: the msg names the source. A net NAME is a guess (+5V_EN is an
  enable signal, not a 5 V rail); put the real worst case in constraints.json `voltages`.
- Check the row: the rating quoted is the extraction's, parsed from free text. A wrong pin
  match, or an electrical-characteristics figure parked in abs_max, reads as a limit. Open the
  datasheet page; if the extraction is wrong, fix the extraction (or add a `pin_ratings`
  entry, which wins), re-validate it, and re-run.
- A 5 V-tolerant pin rated by the "any other pin" row: mark the pin FT in its pinout notes so
  the tolerant row applies.
- A pull-up warning through a series resistor into a clamped pin can be deliberate (a
  datasheet that allows it with an R limit). Confirm the datasheet says so, then waive it
  with the page cited.

- A regulator's worst case: the message quotes the resistors and Vref it used. Check that the
  resistors' tolerance is in their value or parts row (1 % is assumed for a chip resistor
  without one) and that the Vref row in reference/regulator_vref.yaml is the fitted variant.
- A resistor to an unstated line: ask what holds the line. A pin, FET or LED that pulls it low
  puts the whole rail across the resistor. If the line is held closer to the rail (a zener, a
  divider the netlist can't show), state it in constraints.json `voltages`.
- A regulator judged from its row: the rating is the top of the row's input range
  (`Input Voltage(Max)`, `Voltage - Supply`, `Operating Voltage`, `Voltage Rated`), quoted in
  the msg. With no pad names in the netlist the highest-voltage net is taken as its input, and
  the msg says so: if that net is really its output, name the pads or add the extraction,
  which outranks the row. A row that says "boost" or "step-up" isn't judged that way.
- A power IC judged from its row: the limit is the row's too, and the msg cites the datasheet
  page its input pad came from (POWER_IC_FAMILIES). A filled row's top is the recommended
  maximum, below the absolute one (TPS60403: 5.25 V listed, 5.5 V abs max), and it stays the
  bound (#807): a rail between them is outside what the part is specified for, so it fails. A
  TPS3823-33's row lists its threshold options, so its top is 5 V, under the datasheet's 5.5 V
  (#815). Check the page before accepting one, and add the extraction, which outranks the row.

- A fuse or clamp judged by its field: the msg quotes the field, and what the circuit's part takes
  when that is known. If the field is a leftover, correct the field. If the part was swapped on the
  board, put the circuit's part back or pick one rated over the line's highest voltage.

## Fix ladder (cheapest first)
1. Wrong rail: move the pin to the rail it was meant for (3V3, not 5V) in the schematic.
2. The signal must come from the higher rail: a resistor divider for slow inputs, a series
   resistor plus the datasheet's allowed clamp current, or a level shifter for fast or
   bidirectional lines (I2C: pull up to the lower rail instead).
3. A resistor over its Umax: a bigger chip (0805 150 V, 1206 200 V, 2512 500 V) or a
   string of resistors in series sharing the volts.
   A regulator's worst case over a limit: tighter feedback resistors (0.1 % costs cents), or a
   nominal output lower by the overshoot.
4. A capacitor or other passive under-rated: pick the next voltage rating up (derate
   ceramics by at least 2x at DC bias) through the part-sourcer.
5. The part cannot take the rail at all: re-source a part rated for it.
After P5 any added part is board surgery - see reference/recipes/add-part.md.

## Do not
- Do not lower the rail's volts in constraints.json to make it pass; `voltages` is the worst
  case and other checks (creepage) read it too.
- Do not delete the abs_max row. Fix a wrong row against the datasheet page.
- Do not waive an error that comes from constraints or a regulator output.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --constraints <ws>/kicad/constraints.json
bin/pcb-flow gate --gate verify <ws>/kicad/<board>.kicad_pcb
```

## Sources
- docs/competitive-research.md backlog item 5 (Cadstrom-style datasheet rating check).
- scripts/check_ratings.py docstring: rail sources, row parsing, tiers.
