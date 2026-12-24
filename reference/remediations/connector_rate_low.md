# connector_rate_low

A connector on a serial lane is rated for a lower data rate than the lane runs at. An error (#2153):
the board passes every geometry check and the link fails or runs with errors. The origin was a board
with 106.25 Gb/s lanes through two connectors of the 56 Gb/s generation.

- Emitted by: scripts/check_ratings.py (kind="connector_rate_low", error, one per connector, on its
  worst lane)   Gate: verify (P8, via verify_all.py). `datasheet_extract.py --screen` reports the
  same kind as a conflict at P3, for pairs that name their `connectors`.
- Fields: refs, net (the lane's P net), lanes (every pair through the part), lane_gbps, rated_gbps,
  rated_gbd.
- The lane is constraints `diff_pairs[]` (`data_rate_mbps`, `modulation`), followed through its
  series parts. The rating is the extraction's `lane_rating`. A lane up to 7 % over the rating
  passes, because classes are named under their line rates (25 for 25.78, 100 for 106.25).

## Is it real?
Open the datasheet at the page in `source`. Check that the rating is for ONE lane, and whether it is
NRZ or PAM4: "56G" may be 56 Gb/s PAM4, which is 28 GBd. Then check that `data_rate_mbps` is one
lane's rate and not the port's total.

## Fix ladder (cheapest first)
1. Correct a misread rating or a port total entered as a lane rate.
2. Change to the faster part of the family. Compare its host pad layout first: it often differs, and
   then the footprint, the breakout and the launch are redrawn.
3. Run the link at a rate the connector is rated for, if the product allows it, and lower
   `data_rate_mbps` to match.

## Do not
- Do not lower `data_rate_mbps` to clear the finding while the link still runs at the old rate.
- Do not take the rating from the family's name or a distributor's title.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
