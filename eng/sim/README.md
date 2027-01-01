# eng.sim

Circuit simulation behind one solver interface. It is domain-neutral: no
KiCad, no scripts/ imports. pcb-flow's adapter is `scripts/sim_blocks.py`.

| file | what it is | parent |
|---|---|---|
| `__init__.py` | Solver protocol, `register`/`get`, `run_parallel` | a numerical solver behind one interface |
| `ngspice.py` | ngspice shared library, one killable worker per batch | a circuit solver behind that interface |
| `deck.py` | `.param`/`.temp` rendering, measure-card check | rendering a solver input from a template |
| `bench.py` | spec -> decks -> margins: nominal, WCA, MC, temperature | checking a parametrised model against bounds |
| `post.py` | loop margins, settling, band rms from vectors | measurements on sampled responses |
| `models.py` | vendor model index -> fetch -> sha256 pin -> safety check -> cache | resolving a named artefact via a pinned index |
| `blocks/regulator.py` | start-up, load step, loop phase margin | a feedback loop around a plant |
| `blocks/stage.py` | op-amp stage or filter: response, noise, gain spread | a linear R, C, L, op-amp network |
| `blocks/protect.py` | clamp voltage and peak current under IEC surge and ESD | a nonlinear shunt under a standard pulse |
| `blocks/sequence.py` | power-up order, enable chains, PG chains, inrush | a timed dependency graph of gated sources |

Results are JSON. A bound that fails is a finding with a margin and the
corner that set it, not a veto. Every default a block fills in is listed in
`assumed`.

## Things that are not obvious

- **Convergence ladder.** A vendor op-amp model (OPA1678, PSpice dialect)
  can fail its DC operating point at scattered corners: 85 °C fails, while
  84 °C and 86 °C pass. ngspice then aborts the run, prints "simulation(s)
  aborted", and still returns ok with no vectors. `ngspice.py` turns that
  into a `no convergence` error. `bench.py` reruns those decks through
  `CONVERGE` (gear, then a looser reltol, then `.optran`, then gmin) and
  reports `converge: {retried, rescued}`. A deck that no option rescues
  stays a run error.
- **Cost of a vendor model.** One stage with 100 Monte Carlo runs plus
  temperature takes about 37 s on the OPA1678 model, against about 2 s on
  the generic op-amp. The retries account for some of that time.
- **Vendor models are untrusted text.** ngspice runs `.control` and
  `shell`, so `models.check_text` admits model cards only. The index pins
  each model's sha256 (see `reference/spice_models.yaml`).
- **A point that did not run is not a pass.** When a corner, a Monte
  Carlo run or a sensitivity step fails, its measure's band is incomplete:
  `eng.tolerance` counts it in `lost`, and a bound that would pass on
  what did run is `ok: null` ("not judged"), never `ok: true`. A bound
  that already fails stays a finding. `sim_blocks.py` reports unjudged
  checks as findings with `"unjudged": true`.
- **A range the design leaves open is judged at both ends.** A bound with
  `ends` (e.g. a protected pin's ESD r_on, `blocks/protect.py`) passes
  only if both ends pass and is a finding only if both fail; a straddle
  goes to `reported_checks`, its note naming the failed end, and the
  result is `reported`, not `pass`. The bound's `why` names the range and
  its source. An end whose measure did not come back is a finding. A series
  part before a clamp is judged the same way: arced over, and holding.
- **What a block has no model for is said.** The buck block is averaged peak
  current mode. Given another `control` it checks start-up, steady volts and
  ripple only, and returns the load step, the loop and the start-up overshoot
  in `not_checked`. Such a result is `reported`, never `pass`.
- **A loop read off a data sheet is no pass.** With `loop_src` set, the phase
  margin is reported and never judged. A switcher given `rc` and `cc` but no `gm`
  gets 200 uA/V, and `missing_inputs` says so.
- **Single supply.** A vendor op-amp needs its input at mid-rail.
  `stage.py` biases the source there, or the output sits at a rail and the
  gain reads wrong.
- **TPS54424 phase margin.** A margin below the floor still fails. Above
  it the bench asks for a measurement. The schematic model reads 14 deg
  high on TI's evaluation board. `python -m eng.sim.lag` also estimates
  the loop from the area of a separate load transient. That estimate is
  outside the schematic score.

**How far off it is:** [MEASURED.md](MEASURED.md) compares it with
published, measured circuits and says how much margin to keep. The cases are
in `cases/`; `measured.py` runs them.
`python -m eng.sim.measured margins` counts how often a real circuit was worse
than the prediction plus that margin; a kind over 1 in 10 needs a larger margin
or `rely: false` in [margins.yaml](margins.yaml).

Tests: `eng/tests/test_sim_*.py` run on a fake solver, and on ngspice where
the library is found (`ENG_NGSPICE_LIB`).
