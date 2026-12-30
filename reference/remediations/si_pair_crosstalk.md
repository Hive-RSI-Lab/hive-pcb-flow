# si_pair_crosstalk

One declared differential pair (`aggressor`) couples more into another (`net`)
than the listening pair allows: -30 dB from one neighbour, -26 dB (power sum)
from all of them together (`summed`), at the driving pair's top frequency.

- Emitted by: scripts/check_si.py (lib/pairxtalk.py)   Gate: verify (warning)
- Fields: aggressor, net (the listening pair's + wire), next_db, fext_db,
  level_db, limit_db, at_ghz, coupled_mm, min_gap_mm (in plan, below zero where
  one lies over the other), pos (closest point), layer, victim_layer,
  same_way, summed.
- Model: every 0.25 mm the section of all four wires is solved between the
  pours really above and below (lib/impedance.pair_coupling) and summed along
  the run. The report's `pair_crosstalk` lists every routed pair's worst
  neighbours, pass or fail.
- A `not_judged` line names each declared pair it could not judge: no rate,
  edge or f_max_ghz stated, not routed, or no plane to solve against.

## Is it real?
- Which way each lane sends is not known from the board, so the larger of
  NEXT and FEXT counts. NEXT matters where one lane sends and the other
  receives at the same end. Two lanes sent the same way only need `fext_db`
  under the limit. Names alike but for their numbers, with TX or RX in them,
  are taken that way (`same_way`). For any other two, write which way they go
  in the waiver.
- The frequency comes from `data_rate_mbps` (and `modulation: pam4`), the edge
  or `f_max_ghz` in constraints.json: check it is the lane's own.
- It counts the runs only, without pads, vias, connectors or loss. Against
  full-wave solves of 53 Gbaud lanes NEXT read about 3 dB high and FEXT 3 to
  6 dB low. A pair within 6 dB of its limit, found or not, wants a full-wave
  solve of the launch (`pcb-flow sim_solve board`).
- Its limit comes from the standard the lane is built to. A pair with another
  one sets `crosstalk_db`.

## Fix ladder
1. Space the pairs out. The coupling falls fast: at 0.2 mm above the plane,
   going from 0.2 to 1 mm between the near wires takes more than 25 dB off NEXT.
   FEXT on an outer layer falls more slowly.
2. Shorten the run they share. FEXT grows with length; NEXT stops growing
   after about a quarter wave.
3. Put the pairs on inner layers. Between two planes in one material FEXT
   almost vanishes.
4. Put a TX pair next to a TX pair, not next to an RX pair.
5. On two layers (`layer` and `victim_layer` differ), fill the plane between
   them again, or let them cross at a right angle.
