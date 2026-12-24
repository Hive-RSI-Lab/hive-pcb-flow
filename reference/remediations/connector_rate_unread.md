# connector_rate_unread

A connector is on a lane over 5 Gb/s and its rated data rate was not compared: the extraction has no
`lane_rating`, or it gives a symbol rate that only fits if the lane is PAM4 and the pair does not say.
A warning (#2153), because a silent pass here is how a slow connector reached a finished layout.

- Emitted by: scripts/check_ratings.py (kind="connector_rate_unread", warning, one per connector, on
  its fastest lane)   Gate: verify (P8, via verify_all.py). At P3 `datasheet_extract.py --screen`
  puts the same thing in `lane_notes`.
- Fields: refs, net (the lane's P net), lanes, lane_gbps, rated_gbps, rated_gbd.
- A card edge (`Connector_PCBEdge:`) is the board's own copper and is listed in `not_judged`.

## Is it real?
It always is: nothing was compared. The message says which half is missing.

## Fix ladder (cheapest first)
1. Message says "rate not read": find the rated data rate per lane in the connector's datasheet or
   product specification and add `lane_rating` with its page to the extraction.
2. Message says the pair does not state its modulation: add `"modulation": "nrz"` or `"pam4"` to the
   `diff_pairs` entry.
3. The maker prints no rate: use a part that has one, or ask the maker for the S-parameters and have
   a reviewer waive the finding with what they show.

## Do not
- Do not enter the lane's own rate as the rating to clear the warning.

## Verify
```
bin/pcb-flow check_ratings --pcb <ws>/kicad/<board>.kicad_pcb --parts <ws>/parts --constraints <ws>/kicad/constraints.json
```
