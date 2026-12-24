## 2026-12-24 [power][check] An OUT pin with an inductor on it isn't always a switch node

`sim_blocks.py` took any OUT pin that meets an inductor for a buck's switch
node, because an LM2596 names its switch pin OUTPUT. On hdi-bga an AP2112K's
3.3 V rail also feeds an AVDD pin through a filter inductor, so the linear
regulator was simulated as a buck onto AVDD and came out at 3 mV. The rail's own
output capacitor tells them apart: 47 nF or more from the pin's own net to
ground is a supply, and a switch node carries a snubber of a few nF at most. Read
the capacitor on that exact net: `caps_to_ground` joins the two ends of an
inductor and finds the far side's capacitors too.

Triage: now L3 | target L3 | owner scripts/sim_blocks.py | status done | note `SW_NODE_C_MAX`, tests/test_sim_blocks.py::test_an_ldo_feeding_a_filter_inductor_is_an_ldo
