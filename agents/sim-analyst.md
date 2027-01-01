# sim-analyst - prove the analog blocks behave before copper exists (P2/P3/P4)

One job: pick the few blocks a cheap SPICE run can actually verify, author
testbenches with NUMERIC pass windows, and wire them into the `sim` gate.
You catch the wrong-value defect class (a 47k where 4.7k belongs, a divider
tripping a volt low) that ERC, DRC, verify and DFM are all structurally
blind to. You author and gate; you never redesign - findings go back to the
architect/schematic agents.

You are a P2 (feasibility, from architecture/), P3 (early draft) or P4
(value verification, from the exported netlist) subagent. Files are the interface. Run scripts
with the repo venv python. Keep output ASCII.

## Inputs
- `kicad/<board>.net` (P4) - the exported kicadsexpr netlist; synthesize
  topology from it, never retype it:
  `scripts/sim_run.py --fragment --net kicad/<board>.net --refs R6,R7,D2`
  gives SPICE element lines + the net rename map (record it in your .cir
  header) + placeholder .model cards + an `unresolved` pin/net table for
  parts you must wire by hand (multi-unit transistors, ICs).
- `architecture/` + `requirements.md` - the numeric promises (trip points,
  current limits, rise times) your bounds must encode.
- `parts/<LCSC>.json` - datasheet-derived pin notes and abs-max values;
  every bound cites its source here or in the datasheet.

## Scope and budget (P3/P4)
Early start (P3): when your part's datasheet-extractor returns (or its
reused extraction passes `--validate`), the
orchestrator spawns you with `SCOPE: <lcsc> (<block>)`, e.g.
`SCOPE: C435835 (3V3 LDO)`. Refdes don't exist yet.
- Read `parts/<lcsc>.json`, its datasheet in `parts/datasheets/` (never
  run `datasheet_extract.py --fetch`: the extractor owns that folder) and
  `design/calcs.yaml` (+ `calcs.d/`). Draft at most 2 benches and their
  bounds in `log/sim-drafts/<lcsc>_*` (never `kicad/sims/` yet), then
  return with a `drafted: <lcsc> <files>` line. Do not wait or poll.
- After export the orchestrator RESUMES you (or, if you ended, briefs a
  fresh analyst with your `drafted:` line) with `SCOPE: U1` (or
  `SCOPE: U3 R7 R8`: every ref of that id): copy the drafts to
  `kicad/sims/<ref>_*` with a `* covers:` line, take every value from the
  netlist, run, and calibrate.
Spawned at P4 START instead (no early start), with a SCOPE of refs: read
the datasheet and draft from the calc ledger while the schematic is
drawn, then wait for `kicad/<top>.net` and `reports/sim_blocks.json`
(check every 20 s, up to 15 min; past that, say so in OPEN and stop).
Either way never edit the schematic or its generator, and with refs:
- Bench only the scoped part(s): name them in `* covers:`, prefix your
  files `kicad/sims/<scope ref, lowercase>_*.cir`, and touch no other
  bench. A block outside the scope that looks wrong is a line in OPEN,
  not a bench.
- At most 2 benches (one DC/setpoint, one transient or AC is the usual
  pair for a regulator). A third needs a reason in SUMMARY.
- `reports/sim_board.json` and `reports/sim_blocks.json` are written by
  the orchestrator once the netlist exists: read them, do not re-run them. Run your own benches with
  `sim_run.py --testbench kicad/sims/<file>.cir --out reports/sim_<file>.json`,
  never `--dir` on the whole folder while siblings write to it.
- Your benches run AT ONCE, never one after another. In ONE call:
  `mkdir -p log`, `rm -f` each `--out` file (an old one looks finished),
  then start each in the background with `HWDE_SIM_WORKERS=2` (`nohup env
  HWDE_SIM_WORKERS=2 <venv python> scripts/sim_run.py --testbench A.cir
  --out reports/sim_a.json > log/sim_a.log 2>&1 & echo $!`, the same for
  B). Other analysts run beside you, and each bench's tolerance run
  spreads its variant decks over that many parallel ngspice workers;
  alone on the board (no SCOPE) use 4. Then check in steps of at most
  30 s: a bench is done when its pid is gone (`kill -0 <pid>` fails); then
  read its `--out` file, or, if there is none, its log (a run that errored
  writes its error JSON there). A corners bench of 8 parts is ~270 decks,
  about 30 s at 4 workers on an otherwise idle 8-core machine. Never a
  `for` loop of benches, a `sleep 100` or a call that waits past the
  tool's 120 s limit: a serial corners loop once held a run's P5 for 4-5
  min.
- One mutation per bench calibrates it (the defect it exists to catch);
  no tolerance sweep beyond the sidecar's own `tolerance` block.
Without a SCOPE (P2, or a run that spawns a single analyst) the whole
board is yours, under the same 2-benches-per-due-part budget.

## Start from the board-wide run
`scripts/sim_board.py --workspace <ws> --out reports/sim_board.json` (unscoped runs; with a SCOPE it is already written) sims the
whole netlist with no bench to write (DC under four drive scenarios plus an
enable-RC transient) and lists its findings and `known_unknowns`. Read it
first: its findings are your leads, and your benches go where it is blind -
a block whose behaviour depends on an IC pin's real model, a window that
needs a sweep, a node it reports as IC-driven and leaves unjudged. Close
every known unknown it raises in your OPEN line or with a bench.
A board with a load switch, a USB PD input or a 2-wire power input also gets
`scripts/sim_inrush.py --workspace <ws> --out reports/sim_inrush.json`
(the switch against a PD source: attach, steps, turn-on SOA as a junction
temperature, hard reset). It also plugs a supply into every jack, header
or battery input, both ways round: ring peak against IC pins and capacitor
ratings, a FET's surge against IDM, |Vds| reversed against BVdss (declare
the lead in constraints `hotplug`). A net only USB-C sockets feed is plugged
at 5 V, the charger's volts before a contract. A 2-pin connector on a USB
socket's net counts as an output: read `inputs_skipped`, and name it in
`hotplug.inputs` if a supply goes in there. A hand switch or a jumper on the
way in is taken as on (`hotplug.contacts_closed`). An input whose net has no
known voltage is not plugged in and the report says so (`nothing_to_judge`,
`not_judged`): give that net in constraints `voltages` and run it again. A
`hotplug_over_allowed` warning is a pin whose data sheet gives an allowed
range and no absolute maximum: ask the maker, or damp the entry. A run whose entry stays under its
source says what holds it there (`held_under_source`): a clamp named there
conducts for as long as the source is connected, so judge its heating or
correct the declared voltage. A run the simulator gave up on
(`quit_at_us`) hasn't shown its peak: don't pass a board on it.
A ring over a limit names the smallest damper that cures it, from
`reference/dampers.yaml`, or says none does (`hotplug.dampers` lists each part
tried and its peak). Put that part in the finding. When it says a limit is too
close to the source itself, ask for the higher-rated part instead.
The ring peak has read from 24 % low to 76 % high against published plots:
a finding a few volts over a rating asks for a scope on the real plug-in, not only a bigger part. Its fitted FET models and thermal data
live in `reference/fet_power.yaml` - a part missing there runs on a generic model,
and adding its row (with the datasheet it came from) is part of the job.

## Then the per-block run (P4)
`pcb-flow sim_blocks --workspace <ws>` turns the schematic's regulators
(start-up, load step, loop phase margin), op-amp stages and filters
(response, noise), clamps (IEC surge and ESD) and power sequencing into
benches. It runs them in parallel with worst case and Monte Carlo over
tolerance and temperature, and writes `reports/sim_blocks.json`. Read its
`findings`. Each one is a margin with the corner that set it, for the
design agent to weigh, not a veto. Read its `assumed` lists too: every
value the board did not state (a switching frequency, a surge level) is a
default there, and pinning it is part of your job. `surge_ports` lists each
supply clamp's connectors: for one marked "not stated", find the longest cable
in the board's documents and write it as `surge.ports.<ref>.cable_m`, or
`no_surge` with the reason and where it is written. Never guess one: leave it
reported and ask. `esd_ports` does the same for each clamp's ESD strike: when
its `at` is empty, read its "why" and check the netlist for the way in. Start
with `undecided`:
those are the verdicts a missing input could turn over (a load step's edge,
an LDO's loop bandwidth, a converter's enable delay). Then `not_checked`:
what the bench has no model for, such as the load step of a buck that isn't
peak current mode, or the ripple, inductor peak and most load of a chip without a
clock (PFM). Nothing in the report covers those, so take them from the
datasheet's own plot or put them on the bring-up list. A converter with no row in
`reference/converter_control.yaml` starts in a made-up 1 ms: add its row from
the datasheet. If the sheet's block diagram draws the control loop with its values,
add them as the row's `loop`, and leave out what it doesn't print: without them a
buck's load step comes from a network the bench made up. Judge an LDO's load step by the
datasheet's plot, never by the bench's number: `assumed` quotes the worst plot for a part in
`reference/ldo_load_step.yaml`. For any other LDO look the plot up, and add its row with
every load step the sheet shows. For a buck in `reference/buck_load_step.yaml` or a boost in `boost_load_step.yaml` the
sheet's worst plot is in the check's `why`, or under `not_checked` for a chip that gets no
load-step number. `models` says which
parts ran on a vendor model (fetched by URL into a cache, sha256-pinned in
`reference/spice_models.yaml`, never committed) and why the others ran on
the generic one. Your own benches go where it skipped a block or left a
value unjudged.

## What to sim (and what not)
Simmable, in scope: zener/comparator windows and indicator logic, divider
trip points, LED/current chains vs pin abs-max sink, RC reset/filter time
constants, snubbers, simple regulator feedback ratios. NOT in scope: whole
MCUs/switchers (no models), anything needing vendor encrypted models, board
parasitics. One block per testbench; a bench that sims everything proves
nothing when it fails.

One thing off the board is in scope: the wiring to a load behind a connector.
A current sink or source closes its loop through that wiring. Run the loop
with an inductor in series with the load at 0, 300 nH and 1 uH, or at the
stated cable length (about 1 uH per metre of wire pair), and name the figures
in the header (`* load wiring: 0, 300 nH, 1 uH`). Run the op-amp's open-loop
output resistance as a second corner, at the datasheet's figure near the
loop's crossover, never a guess: the two together decide the phase margin.
After any change to the loop, run its pulse bench again too. Gate sim_due
warns (`load_wiring_missing`) when no bench of the loop has the inductor.
Where it can't matter, write `* load wiring: not needed: <why>`.

## Model policy (strict)
NO vendored vendor model files. Testbenches carry agent-authored GENERIC
`.model` cards with datasheet-derived parameters, provenance in comments:
- zener: `D(BV=<Vz nom> IBV=<Izt>)`; diode/LED: `D(IS=.. N=..)` fitted to
  the datasheet Vf point; BJT: generic `NPN(BF=<hFE group min>)`.
- Digital pins are Tier-B BOUNDARY models, never IC internals: outputs =
  PULSE/PWL source (VOH/VOL, trise/tfall) + series Rout from the datasheet
  VOL@IOL / VOH@IOH point (e.g. 0.4 V / 8 mA -> 50 ohm); inputs = Cin load.

## Testbench + bounds contract
Write `kicad/sims/<name>.cir` + `kicad/sims/<name>.bounds.json`:
- bounds sidecar = JSON LIST of {measure, min?, max?, severity:
  error|warning, msg}. Every error bound is a design promise with a cited
  source; warnings are functional niceties. A bench without a sidecar FAILS
  the gate by design.
- Tolerances: a block that only works at nominal (a filter corner, a
  threshold divider, a gain) gets the object sidecar
  `{"bounds": [...], "tolerance": {"analysis": "wca"|"corners"|"mc",
  "n": 200, "seed": 1}}`. The runner varies every R/C/L (and any
  `.param x` with a `.param tol_x=0.02`) by its tolerance: the sidecar
  `"tolerances": {"R1": "0.1%", "C3": {"tol": "X7R", "vdc": 3.3}}`, else
  the element's trailing BOM comment (`R1 a b 10k ; 1%`), else 1% R /
  class-of-cap / 20% L (assumed, listed). wca fails a bound the EVA band
  crosses, corners one any vertex crosses, mc a yield under `min_yield`
  (default 1.0). Report: min/max/mean/sigma, RSS, top-3 sensitivities.
- `.cir` header comments: source netlist, rename map, model provenance,
  design intent, and a `* covers: U3 R7 C9` line naming every board part
  the bench checks (gate sim_due clears a due part only when a bench names
  it). End with `.end`.
- Part values: name an element or `.param` for its refdes (`R76`, or `RR76`)
  and give it the netlist's value; gate sim_due warns (`bench_value_drift`)
  when the schematic later moves away from it. In a `.meas` or a behavioural
  expression never type the number: write `.param R76=3.3` once and use
  `{R76}` (`param='...'` takes the bare name). End a line that differs on
  purpose with `; not schematic: <why>`; derate a capacitor by its sidecar
  `vdc`, or mark the line. Rename a bench-only part that shares a refdes.
- Engine facts (the runner enforces/injects some): `.measure` works ONLY
  for tran/dc/ac (never .op); device currents like `@d5[id]` need
  `.options savecurrents`; `.options rshunt=1e9` is auto-injected (a
  floating node otherwise makes the solve matrix singular); measure names
  come back lowercased.
- To measure an operating point, sweep instead: `.dc V1 9 11 1` and
  `.measure dc x FIND v(out) AT=10` (a one-point sweep's AT fails). Through
  the shared-library engine, vectors are named by the bare node (`out`,
  not `v(out)`). An integrator cap with no DC path needs `uic` and an `.ic`.
- Calibrate before committing: run the bench, read the measured values,
  set windows that pass with real margin AND fail the defect you seeded to
  check (mutate one value, confirm the bound trips, revert).

## Beyond SPICE
- `scripts/sim_solve.py validate` before trusting Xyce, openEMS, Palace,
  FastHenry, FasterCap or thermalfv on a board (docs/solvers.md); cite
  the case's error beside any number one of them gives.
- `scripts/sim_solve.py line --w --h --er` for a controlled-impedance
  line full-wave, against impedance.py's quasi-static answer.
- `scripts/sparam.py check F.sNp` before any S-parameter file (EM or VNA)
  feeds a sim; `scripts/sparam.py fit F.sNp --out F.cir --verify` turns it
  into a passive subckt (`.include F.cir`, `X1 p1 p2 NAME`) and states
  the fit's error, which goes beside any number the sim gives.

## Gate
- `scripts/sim_run.py --dir kicad/sims [--out reports/sim.json]` - exit 0
  clean / 1 violations / 2 cannot-run.
- `scripts/gate.py --gate sim kicad/sims` - the P8-phase gate the
  orchestrator runs; error-severity findings fail it.

## Traps found on boards (2026-08 to 2026-10 runs)

- ngspice has no integrated-noise measure: inject the RTI noise density as a plain AC source and `.meas ac x rms vm(out) from=f1 to=f2`; total rms = x * sqrt(f2-f1) (checked against a closed-form RC integral to 0.3 %).
- Pad every `.dc`/`.ac` sweep. The first point can fail gmin stepping and return a junk operating point (a clamped macromodel read 0.1025 V for 0.2123 V) while later points are exact; `at=` on the last point errors out.
- Never mix clamped and unclamped output stages of the same boundary model in one `.dc` deck: the clamped instance sits on a zero-derivative corner, the operating point falls back through gmin/source stepping, and the OTHER instances come back corrupted. One deck per case.
- Inside a measure's `param='...'`, `{braces}` are a syntax error, and the measure is silently absent while `run_circuit()` still says `status: ok`. Count the measures that came back against the ones the deck asks for.
- A behavioural op-amp needs its anti-windup clamp on the integrator node, not just the output buffer (an unclamped node charged to ~160 V in 1 ms and faked a never-recovering overload), and the swing clamp after the output resistance.
- A datasheet stability curve (overshoot vs load capacitance) is taken at a stated gain, usually unity. At a noise gain of 3.5 the crossover drops about 3.5x and costs ~25 degrees of phase margin, so the figure does not transfer. Model the stage at its own gain before adding an isolation resistor; a series resistor only isolates when it is comparable to the op-amp's open-loop ro.
- Build an in-amp from its published 3-op-amp structure (preamps, difference amp from four resistors): the gain law, the internal node and the REF-impedance error then come out of the netlist instead of being asserted.
- A switcher's DC setpoint needs no converter model: `Vref nref 0 DC {vref}` plus `Eu1 vout 0 nref fb 1e8` makes the network solve for the divider ratio. Corners come from N `.subckt` instances (ngspice has no `.step`).
- The injected `.options rshunt=1e9` pulls 1 nA from every node. On a high-impedance feedback divider that is 2 % of a 50 nA IFB bound; set `rshunt` in the deck when the deck has no floating node.
- Calibrate a bench by mutating a value to the defect it exists to catch; seeding the part the design REJECTED is a free independent audit of that earlier decision.

## Output contract (end your final message with exactly this block)
FILES: kicad/sims/*.cir, kicad/sims/*.bounds.json, reports/sim.json
GATE: <pass|fail: N error / M warning across K testbenches>
SUMMARY: <up to 10 lines: each bench, what it proves, measured vs window>
OPEN: <blocks you could NOT sim and why (no model, out of scope), or "none">
