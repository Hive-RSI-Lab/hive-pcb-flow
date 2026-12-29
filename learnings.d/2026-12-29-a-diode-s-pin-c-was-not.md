## 2026-12-29 [assembly][check] A diode's pin C was not read as its cathode, so two backwards diodes passed

eda-crossover-altium's D1 and D2 are BZV55B3V6 (LCSC C545380). LCSC names that
part's pins C and A. `cpl_verify` knew K, KA and CATHODE, not C, so it found the
cathode on the board and none on the model. It then matched the two pads by
number and called them `ok`. The board's pad 1 is the anode and LCSC's is the
cathode, so `bom_cpl` had written both turns 180 degrees off.

The board side had the same gap: a symbol made from an EasyEDA part names its
pins C and A too. Both sides now read their pin names with one function,
`pin_roles`. C counts as the cathode only on a part whose two pins are A and C;
anywhere else it is a collector or a switch's common.

Over 59 boards and 3,974 placed parts only these two changed verdict, because
imported footprints keep LCSC's own numbering. The fault needs a footprint
numbered by someone else, which is what a board from another tool has.

Lesson: when one side of a check names something and the other side doesn't, the
fallback must say it is one. A polar part matched by number now says so in its
`basis`.

Triage: now L2 | target L2 | owner scripts/cpl_verify.py | status done | note tests/test_cpl_verify.py (test_a_diode_model_with_pins_a_and_c_lands_c_on_the_boards_k and the three after it)
