# si_stub_long

A dead-end branch of a fast net - copper that leaves the net's longest
pad-to-pad path and does not rejoin it - has a one-way delay over a sixth of
the class's edge (t_rise / 6). The edge runs to the branch's end, reflects and
comes back as a step or a dip at every receiver on the net.

- Emitted by: scripts/check_si.py (rule 9)   Gate: verify (warning)
- Fields: net, pos (where the branch leaves), tip (its far end), refs (the part
  there; empty for open copper), stub_mm, stub_ps, t_rise_ns, length_mm (the
  main path), si_class.

## Is it real?
- The edge is the class's fastest driver. A slower one is `constraints.json`
  si.nets[net].t_rise_ns, from its datasheet, not a waiver.
- A branch that ends in a resistor to a rail, of at most twice Z0, counts as
  terminated and is not reported. An AC termination (R and C in series to
  ground) is not recognised: say so in a waiver.

## Fix ladder
1. Refs empty: the branch goes nowhere. Delete it.
2. Route the net through its pads in a chain (driver, load, load) in place of
   a T, so each load's branch is only its pad.
3. Move the branch's load next to the main run.
4. A net with two long arms by design (one driver in the middle) wants a
   series resistor per arm at the driver.
