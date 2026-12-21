# magjack_led_unprotected

A pin on a barrier connector (an RJ45 with integrated magnetics) that is not one of the
transformer's lines has no ESD clamp and no shunt capacitor at it. One warning per pin.

- Emitted by: scripts/check_esd.py (`barrier_guard`, #1587)   Gate: verify (P8)
- Severity: warning. Fixer domain: schematic (a clamp or a C to add at the pin).
- Fields on the violation: pos, layer, net, refs (the connector). The line's fact in the report
  carries barrier, barrier_unprotected, or barrier_guard {ref, by, mm, routed} when it is covered.

## Why it matters
check_esd does not judge a magjack's lines: the cable side belongs to the transformer, and the
board side never sees the strike's common mode. That holds only for the transformer's pins. The
LED leads, and any other pin the jack wires straight through (a PoE centre tap, a shield
strap), go from the cable end of the jack to the board with nothing between them. A finger on the
jack's LED window or a charged cable puts the strike straight onto the LED driver pin.

## Is it real?
- Judged only on a connector check_esd treats as a barrier: BARRIER_RE (HR911105, magjack,
  integrated magnetics) on the Value, library or part properties, or constraints
  `esd.barriers`.
- Not judged: a ground net; a net in constraints `diff_pairs` (p / n) or with a `voltage` in
  `voltages` / `nets`; a supply rail (check_esd's power rule); and a pair by name on the same
  connector (ETH_TXP / ETH_TXN, a last P / N or + / -).
- Covered: a clamp pad (check_esd's clamp rule), or a two-pin C of 100 pF or more to ground, on
  the pin's net within 10 mm along the tracks. With no routed path the straight line is used, and
  barrier_guard.routed is false.
- A PoE centre tap fires too. If a bridge's input TVS covers it, or it is a transformer line,
  declare its voltage in constraints `voltages`.

## Fix
1. Put an ESD array (a low-capacitance TVS, e.g. a PESD or ESD5Z part) from each LED lead to
   ground, within a few mm of the jack's pin.
2. Or put a 100 pF to 1 nF C to ground at the pin. It takes a share of the IEC source's 150 pF
   charge, and the LED's series resistor limits what is left.
3. If the pin is a transformer line, declare it: add the pair to constraints `diff_pairs`, or
   the net with its voltage to `voltages`.

## Verify
```
bin/pcb-flow check_esd --pcb boards/<name>/kicad/<name>.kicad_pcb --constraints boards/<name>/kicad/constraints.json
```

## Sources
- hive-pcb-flow issue #1587
- check_esd.py `barrier_guard`, `declared_nets`, `named_pairs`, BARRIER_RE
- IEC 61000-4-2:2008 Figure 1 (150 pF / 330 ohm source)
