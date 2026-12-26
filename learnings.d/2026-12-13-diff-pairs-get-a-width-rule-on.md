## 2026-12-13 [rules_gen][diffpair][impedance] Diff pairs get a width rule on stripline layers only, never on F.Cu/B.Cu
Found on bench-linux imx6ull-sbc (6-layer, JLC06161H-3313), followup 2, 2026-12-13.
`diff_pair_rules` solves the outer microstrip width for every pair (`w`
from `imp.diff_pair`, kept in the facts as `width_mm`), but it emits
`track_width` rules only for stripline layers (`aiee_diff_w_<pair>_In<n>`).
On F.Cu and B.Cu nothing enforces the width. The USB pairs there had been
drawn at the 0.095 mm DDR width (the 90 ohm solve is 0.1276 mm with a 0.13 gap)
and measured 109-119 ohm. The Ethernet pairs measured ~123 ohm against 100.
DRC was clean, and only check_diffpair, run late, showed it.

Fix used on the board: hand rules `a7fdd_diff_w_<pair>_F/_B` with the solved
window and the same courtyard neck-down condition the inner rules use.
Proposed in the module: emit `aiee_diff_w_<pair>_outer` (layer "outer",
`_neckdown(cond, bga_refs)`, `_width_window(w, floor)`) next to the
stripline rules. The width is already computed.

Triage: now L2 | target L2 | owner scripts/rules_gen.py | status done | note `aiee_diff_w_<pair>_outer`, tests/test_pair_outer_width.py::test_live_only_the_narrow_main_run_is_reported
