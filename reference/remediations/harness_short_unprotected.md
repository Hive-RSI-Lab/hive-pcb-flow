# harness_short_unprotected

A chip input goes straight to a connector pin, and another pin of that connector carries more volts than
the input stands. One short in the cable, a bent contact or a slipped probe burns the chip. An error
(#1595). The usual case is a USB-C CC pin rated 8 V beside a VBUS that negotiates to 20 V.

- Emitted by: scripts/check_ratings.py (kind="harness_short_unprotected", error, one per IC pin, on its
  worst connector)   Gate: verify (P8, via verify_all.py).
- Fields: refs, net, pin, connector_pin, short_to, short_net, short_v, limit_v, rating (where the limit
  came from).
- The limit is the pin's absolute maximum in the part's extraction. One written against a supply
  ("VDD + 0.3 V") takes that supply's volts on this board.
- The short's volts are the highest on any other pin of the connector: constraints `voltages`, the power
  tree, the net's name, or the clamp volts of a TVS on that net.
- Protected is any series resistor over 0 ohm, or a TVS, an ESD array or a diode to a rail on the net. A
  bead, a fuse, a net tie and a closed jumper are not protection. How good the clamp or the resistor is, is
  not judged.
- Left out: connectors inside the product (constraints `esd.internal`, flat-flex, board-to-board,
  Tag-Connect). `esd.external` puts one back.
- An input tied to a supply rail is in the fact `harness_shorts` with `ok` null and raises nothing: that is
  a short between two rails, and a resistor at one input does not save the rail's other parts.
- An input with no voltage rating, or one that follows a supply of unknown volts, is in `not_judged`.

## Is it real?
Open the datasheet's absolute maximum table and read the row for this pin. Then look at the connector: are
the two pins in one cable or one plug? A pin-header that only takes a jumper on the bench is less likely to
short than a plug, and still counts.

## Fix ladder (cheapest first)
1. A clamp from the line to ground that starts to conduct above the signal's level and holds the line under
   the limit. For USB-C, a CC/SBU protector rated for the full VBUS.
2. A series resistor, where the signal's speed allows it. Size it so that (short volts - clamp volts of the
   input) / R is under the pin's injection current.
3. A chip whose pin stands the voltage.
4. Swap the connector's pins so that a ground sits between the two. It lowers the odds and doesn't clear
   the finding.

## Do not
- Do not lower the declared voltage of the rail to pass.
- Do not name the connector `esd.internal` if a cable leaves the box.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
