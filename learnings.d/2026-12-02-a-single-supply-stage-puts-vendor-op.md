## 2026-12-02 [sim][eng.sim][vendor-model][convergence] A single-supply stage puts vendor op-amp models where they find a false operating point: move the deck's ground so mid-supply is SPICE 0 V
Found adding vendor models (#1685) and converter switching-frequency rows (#1682), branch a33f7/sim-gaps, 2026-12-02.
On the same +12 V single-supply stage, the TI OPA134 model reported -83 dB
of gain. Its DC operating point had the output at 496 V and IN- at 14.4 V,
with no convergence error, so the run looked fine. OPA1612 landed about
40 mV off. Every model solved correctly with the same stage split around
0 V. None of the bench's convergence options (gear, reltol, .optran, gmin)
helped, because the solver had converged, just to the wrong point. The fix
is to give the board's ground its own node at -mid (a voltage source), so the
op-amp's mid-supply sits at SPICE 0 V, and to .nodeset its signal nodes to
0 V. Only DC levels move, so small-signal results are unchanged. One
OPA1678 corner (5 V) solved only unshifted, so the bench gained a spec
`fallback`: text edits that undo the shift for the decks that still fail
after the convergence ladder. A fallback run is then checked the same way:
an op-only copy of its deck must hold the op-amp output inside the rails
(the spec's `guard`), or it counts as not converged (converge.false_point),
and the report warns how many runs solved only with the fallback.

Two smaller lessons from the same change. The SY8303 application note
states its range right (500 kHz to 2.5 MHz) but writes the equation as
Fsw = 105/RFS kHz where the result is in MHz (its own 200 k = 0.5 MHz row
shows it): the row uses k = 1.05e11, with a note. And sim_blocks read
every row's fsw_hz, so any rt row raised KeyError there (check_current
has read rt rows since #1458); sim_blocks reads them now.

A vendor model's ringing is a result, not a bug. OPA1612 (40 MHz GBW) with
10 k / 10 k feedback rings near 10 MHz (PM about 0 deg), because ~10 pF of
input capacitance puts a feedback pole under its crossover; 10 pF across
the feedback resistor fixes it. The band measure then reports the 30 dB
resonance as the "gain", so read the loop check before the gain.

Where else it applies: any solver that can converge to a nonphysical
point (a DC operating point, a nonlinear static solve). Check that the
answer is physical (an output inside its rails) and not only that it
converged; the bench's fallback guard does that, but the shifted
run is still trusted on convergence alone.

What was missing: no TI or vendor model file for NE5532, LM4562 or
NJM4580 (still generic). The band measure does not tell a resonance from
the pass band.

Triage: now L2 | target L2 | owner eng/sim/blocks/stage.py | status done | note ground shift + nodeset in stage.py, fallback edits and guard in bench.py, tests in tests/test_sim_blocks.py and eng/tests/test_sim_bench.py
