## 2026-12-24 [sim][check] A capacitor the simulator could not read was simulated as a perfect one

`sim_blocks.py` gave every regulator output a 5 mOhm ceramic, whatever the board
carried. A linear regulator with one 22 uF, 0.8 ohm tantalum was shown a small
load-step dip; its real capacitor makes it 7.6 %, past the 5 % limit. The ESR was
in the parts data all along ("800m\u03a9@100kHz"), but the shared value parser
returned nothing for that text, and reads "15 m\u03a9" as 15 ohm. The new reader,
run over 75 boards before merging, found ten regulators with a bulk output
capacitor, eight of them with no ESR stated anywhere.

Lesson: when a tool fills in a part's property by default, the default must match
the kind of part on the board, and a kind with no safe default gets "reported,
not judged". A number the parser drops must not turn into the ideal value.

Triage: now L2 | target L2 | owner eng/sim | status done | note tests/test_sim_blocks.py::test_a_bulk_cap_with_no_stated_esr_is_unknown
