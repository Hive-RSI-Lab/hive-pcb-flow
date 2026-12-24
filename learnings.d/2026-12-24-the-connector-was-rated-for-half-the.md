## 2026-12-24 [pcb][signal-integrity] The connector was rated for half the lane's speed
Found working #2153, 2026-12-24. An 800G-class board carried 106.25 Gb/s lanes
through two connectors of the 56 Gb/s generation. The constraints had the lane
rate and the datasheets had the rating, but nothing compared them. The faster
part of the same family has different host pads, so finding it after layout
meant a redraw.

Now extractions have a `lane_rating` (per lane, with NRZ or PAM4 and the page),
check_ratings raises `connector_rate_low` when a connector is rated under its
lane, and `connector_rate_unread` when a lane over 5 Gb/s has no rating to
compare. `datasheet_extract --screen` does it at part selection for pairs that
name their `connectors`.

Lesson: compare the connector's rated rate per lane with the lane's when the
part is chosen, and check whether a "56G" on the title page is NRZ or PAM4.

Triage: now L2 | target L2 | owner scripts/check_ratings.py | status done | note tests/test_check_ratings_2153.py, mutants connector-rate-low, connector-rate-unread
