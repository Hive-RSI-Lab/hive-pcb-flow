## 2026-12-26 [board-edit][checks] A pad with no spokes, and pours filled for the board as it was
Notes from a handheld board's review (#2000). A thermal relief put on a pad to
stop a part standing up left the pad without enough spokes, and a DRC that
read the saved pours passed on copper that no longer fit the pads. A rip that
matched no track came back with nothing said. A slide switch whose metal shell
is pad 4 was read as a two-pole switch, so its regulator's enable was called
stuck low.

Lesson: an edit says what it left behind. After pads or parts move, the pours
are old until they are refilled; a thermal relief is only right once the new
fill has been checked; a selector that picks nothing is reported.
Triage: now L2 | target L2 | owner scripts/place_edit.py | status done | note pours_stale and the refused relief in place_edit, the empty-selector warning in route_edit, one-pole switches in pin_contracts, PicoBlade numbers in connector_mating.yaml; tests/test_place_edit_holes.py, tests/test_route_edit_eco.py, tests/test_pin_contracts.py, tests/test_mating.py
