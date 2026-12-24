## 2026-12-24 [sim][verification] A default that says "generic" can hide a circuit that is wrong

The linear regulator block read half the real load-step dip on its one measured
board, and the miss was put down to the generic 300 kHz loop bandwidth. Two more
measured boards, predicted before anyone read their plots, came out up to 14 times
too shallow, and no bandwidth explained that: 5.6 mV predicted where the output
capacitor's own ESR drops 75 mV. The loop was built for a ceramic output; with a
tantalum one its gain went flat above the capacitor's zero and never crossed one
at the bandwidth the user entered. A check that needs no measurement would have
found it: sweep the block over every kind of part it accepts, and compare with a
bound worked out by hand (a fast edge dips by about ESR times the step).

Triage: now L3 | target L3 | owner eng/sim | status done | note eng/tests/test_sim_blocks_ngspice.py::test_an_ldo_with_a_tantalum_output_dips_by_its_esr
