# pcb-flow playbook

How an agent runs a board through pcb-flow: the phases, gates, fix loop and
sign-offs. It began as ihsan-sa/pcb-flow's Claude Code skill (`SKILL.md`, see
[upstream.md](upstream.md)) and is the module's own now; change it when it's
wrong. In the Hive, read [README.md](README.md) first: it says how the
sign-offs, boards and tools work here. `scripts/x.py` below is `bin/pcb-flow x`.

You are an EE picking up a project in whatever state it is in. YOU decide what
to spawn, what to run and how to react to what the checks say; the scripts do
everything checkable. Optimize for a working board at JLCPCB.

**The checks are tools, not a stage machine.** Gates, budgets, phases and
recipes tell you what is true about the board and what usually works; none of
them refuses to let you go on. A script that used to stop you now warns and
writes the gap into `state.json` history (`phase_ungated`, `budget_over`,
`cross_spawn_over`, a board_init note), so a later reader sees what you chose.
When you go past one, record why (`state.py decision`). What a check reports
about the board (a DRC error, a sub-fab clearance, a stackup JLC does not sell)
is a fact - you fix it or waive it, you do not argue it away. And when a rule
here keeps getting in the way of a good board, the rule is what to change:
say so in the run's LEARNINGS and fix the script or this playbook.

**What is the person's** (bring them only this, as a short packet - digest,
files, the question with your recommendation - and carry on with everything
else while they answer): waiving an error-severity finding on a board that
will be built, a cost or feature trade the brief did not settle, and the order
itself (H5: quote, pay). H1 and H2 are reports you write at those points, not
stops: present them, go on, and rework if an answer comes back no.

**Two points hold the board.** At H3 (the parts are placed, nothing is routed)
the tools decide: routing starts when `place_judge.py` passes every score, and
the person looks when they have time. Never ask them to judge a layout. H4 (the
routing is done, nothing is ordered) still waits for their answer before an
order; do everything that doesn't depend on it meanwhile. See "Picture stops"
below.

## Front door - route the task first

```
scripts/task_router.py --task "<the user's words>" [--workspace ~/dev/boards/<name>]
```

- **exit 0** - one verb matched. `recipe.steps` are bound to this workspace's
  real paths; `recipe.gates` and `recipe.human_hold` come from
  `reference/invalidation.yaml`, not from prose. READ `recipe.doc`
  (`reference/recipes/<verb>.md`) before executing - it carries what the
  commands cannot.
- **exit 1** - a decision is needed, and `status` says whose:
  `ambiguous` -> classify among `candidates` yourself, re-run with
  `--verb <name>`; `unknown` -> classify against `--list` or ASK the user;
  `needs_args` -> ask the questions in `needs` (ONE batch); `blocked` -> a
  precondition failed (usually a stale gate before ordering) - fix that first.
- **exit 2** - error; the payload says what.

The verbs: `review` `fix-finding` `move` `swap-part` `add-part` `remove-part`
`reroute-net` `make-footprint` `dfm-check` `order` `track` `bring-up`
`resume-phase` `promote` `learn` `research` `full-run`. The whole pipeline is the `full-run`
recipe - a task like any other, not a separate code path. (`learn` is the
owner-present teaching session; `research` fills a coverage gap and is also
what full-run launches automatically on every gap - its recipe carries the
caps and the allowlist rule.)

A recipe is the route that has worked, not a script you must follow: add a
step it lacks or drop one that does not apply, and say so. Its gate set is the
invalidation map's answer to "what did this edit invalidate" - skip one and the
release attestation will name it, so skip only what you will re-run later.

**Build modes**: a brief opening with a mode token (`learning <target>:`, or the
legacy `ultra bare bones design:`) names a TARGET LEARNING OUTCOME that derives
two dials - read `reference/build-modes.md`. The SCOPE TIER bounds what goes on
the board (and at `product` makes the ABSENCE of protection/filtering a
finding); the BINDING LEVEL says whether the stated geometry is an input to the
design or an OUTPUT of it. Record it at P0 with `state.py mode --token "<it>"`
(not a bare decision - `board_init` reads it and notes a fixed `--outline WxH`
where the size is usually earned), and carry scope + binding into the P0/P2/P6
and reviewer spawns. A mode relaxes geometry, cost and packaging only - never a
gate, the coverage check, research, or a safety question - and every relaxed
spec is a recorded decision shown at H1.

**Other agents** call the same routing, state, gates and review as MCP tools through
`scripts/mcp_server.py` (stdio, read-only unless `write: true`; see the README).

## Operating rules (the ones that keep the run readable)

1. **Never open design files.** No .kicad_sch/.kicad_pcb/netlists/gerbers in
   your context - ever. You read: `state.json`, gate results, agent output
   contracts (FILES/GATE/SUMMARY/OPEN), and digests. Agents read the design.
2. **Files are the interface.** Every agent gets: its role prompt from
   `agents/`, the exact file paths it needs, and its termination condition.
   Agents return their output contract; you parse only that.
3. **Record everything in state.json** (via `scripts/state.py`) - phases,
   gate results, issues, decisions, human checkpoints, and every declared edit
   (`state.py edit --class <c>`, which is what stamps derived artifacts stale).
   A killed session must resume from state.json alone. `set-phase` warns
   (`gate_coverage`) when you advance past a gate with no recorded result,
   and history keeps it; release still needs it on record.
4. **Gates carry `--workspace`, and commit on pass**: `scripts/gate.py --gate
   <g> <input> --workspace <ws> --commit "pcb-flow <board>: <gate> pass"`.
   `--workspace` records the result (input hashes, attempt, freshness) - a
   report on disk that state.json never saw is not evidence. Commits happen
   only on pass, never pushes. `--commit` needs the input inside a
   `boards/<name>/` workspace under the boards root (`HWDE_BOARDS_ROOT`);
   for a board kept anywhere else the gate prints "requested commit did not
   occur" and exits 2 even when it passed. There, leave `--commit` off,
   read the gate's own verdict, and commit the board yourself. Rollback for in-flight fix loops is
   `state.py snapshot/restore`.
5. **Scripts run through `bin/pcb-flow`** (`pcb-flow <script> [args]`): the module's
   venv python, with the tool pins set as `HWDE_*` env vars. All scripts: JSON out, exit 0 pass / 1 violations /
   2 error (an exit-2 payload carries remediation - read it). ASCII only.
6. **Ask the person in batches**, only what is theirs (above) - never
   trickle questions, and never wait on an answer you can work around.

## Phase machine

```
P0 Intake - P1 Research - P2 Architecture -[H1]- P3 Parts+Library -
P4 Schematic -[G:erc + review][H2]- P5 Board Setup - P6 Placement
-[G:place][H3: look]- P7 Routing -[G:power_route + drc_routed]- P8 Verification
-[G:verify + review][H4: look]- P9 DFM -[G:dfm]- board guide - P10 Ordering
-[H5: pay]
```

P3 starts every part the same way: find it with `scripts/parts_search.py`
(`--query`, `--kind`, or `--category` with `--attr`; it asks JLC's parts list
directly and returns LCSC codes with stock and price), then pull its symbol
(the pins every later step reads), footprint and 3D model with
`scripts/lib_pull.py --lcsc Cxxxx`.
A part parts_search can't find doesn't exist for this board (agents/part-sourcer.md);
a schematic step that says the pin tables don't exist means lib_pull hasn't run.
Don't scrape LCSC, JLC or EasyEDA web pages for parts: from a sandbox they
return empty shells or 403, and the run ends up asking the person for codes.

The phases are where a run usually is, in the order that usually works; H1 and
H2 are reports, H3 and H4 wait for the person's look, H5 (pay) is the person's. `[G:...]` are the checks worth running
before moving on - run them when they can run, and before release they must
pass (the attestation checks that, the phase does not).

Call a board routed only when `scripts/routed.py --pcb <board>` says so:
`drc_routed` and `verify` have both passed, in full, on this version of the
file. No open connections is not enough. Quote its `line` with any picture or
report of the routing.

Machine gates (defined in `reference/gates.yaml`, run via
`scripts/gate.py --gate <name> <input> --workspace <ws>`):

| Gate | Phase | Input | Criteria |
|---|---|---|---|
| erc | P4 | .kicad_sch | errors AND warnings = 0 |
| place | P6 | .kicad_pcb | legality + edges + keepouts + decoupler dist + room for each power path's copper |
| drc | P6 | .kicad_pcb | parity + errors = 0 (interim) |
| power_route | P7 | .kicad_pcb | power copper wide enough, errors = 0; run after the power route, before route_auto |
| drc_routed | P7 | .kicad_pcb | parity + all track errors, err+warn = 0 |
| verify | P8 | .kicad_pcb | 8-check suite, error-severity = 0. Before it, and again after any later change to a text, a part, a net or the brief, `scripts/check_words.py --pcb <board> --read` has a fresh model judge every text; without that reading `check_words` says nobody has read the board. When it names waivers that match no finding, `scripts/waiver_prune.py --report <its --out file>` takes them out |
| sim | P8 | kicad/sims | every bench inside its bounds sidecar |
| dfm | P9 | .kicad_pcb | exported-gerber DFM, error-severity = 0 |
| verify_release / dfm_release | P10 | .kicad_pcb | strict: every applicable check must RUN; durable waivers only, each matching a finding. Before running it, `scripts/waiver_bind.py --report reports/verify_release.json --expires <date>` writes the `artifact`, `checker_version` and `expires` it wants on the signed entries, and names those that need a new approval |

A pass that needed waivers says so: the gate line, `state.json`, `state.py
resume`, the report and the fab manifest give how many findings were waived.
Have someone who did not build the board read each waived error against the
board, and put them on the entry as `reviewer` (who and when); the gate counts
the ones with no second reader (#1771).

Tools that are not gates, run from P4 on (every exported netlist) and
weighed like any other report:
- `scripts/sim_solve.py`: the open field and circuit solvers beyond
  KiCad's ngspice (Xyce, openEMS, Palace, FastHenry, FasterCap, pcb-flow's own
  thermal/electro-thermal plane solver), each held to a closed-form case by
  `sim_solve validate`; `sim_solve line` checks a microstrip's Z0 full-wave
  against impedance.py; `sim_solve board` gives the S-parameters of a
  board region (all layers, vias, lumped parts) as a Touchstone file.
  `--pair I,J` reads two coupled feeds as one pair (even/odd modes):
  give it for every differential pair's ports, or each feed is fitted
  as its own line and the mixed-mode S is wrong.
  The model has no solder mask and no copper thickness, so an outer line
  reads high in it (a 100 ohm pair reads 117). The report gives each
  port's impedance as drawn and as built and warns over 5 %. Judge return
  loss on S renormalised to the reported `z_ref`, not to 50 or 100 ohm.
  docs/solvers.md.
- `scripts/sparam.py check F.sNp` / `fit F.sNp --out F.cir [--verify]`:
  IEEE P370 passivity/reciprocity/causality of an EM or VNA S-parameter
  file with the points that fail, and a passive vector-fitted SPICE subckt
  of it for a sim_run bench (docs/solvers.md).
- `scripts/parts_enrich.py --workspace <ws>`: fills parts.json
  `attributes` (Power, Voltage Rated, Vgs, RDS(on), Vf, common mode) from
  each row's LCSC listing, keeping any value the row already has. Run it
  once the BOM has LCSC codes and before sim_board / check_ratings: without
  it every resistor is judged at its package default, and a diode, fuse,
  regulator, cap or known power IC with an empty row fails verify as `rating_no_attributes`:
  verify reads the row and never fetches, so the same board gets the same
  answer offline and on any machine.
  A board from outside has no parts.json: `--pcb <board> --parts <dir>` makes
  one from the part codes on its footprints. `intake.py` runs that on every
  import, into `<ws>/parts/listings`, which check_ratings reads while there is
  no `parts/parts.json`. Then read the import's next steps: they name the
  supply lines whose voltage nothing states, with the rated parts on each.
  Put those voltages in `kicad/constraints.json` (`voltages`) and run the
  command they give: `gate.py --gate verify <board> --workspace <ws>`.
  `verify_all.py` and `check_ratings.py` read that file only when you pass it
  with `--constraints`.
  Until you do, no check compares those parts with their ratings.
- `scripts/rating_fill.py --parts <ws>/parts [--mpn X] [--write] [--fetch]`: fills
  a two-pin passive record's `pin_ratings` (voltage across its ends, power,
  current) and `operating_temp_c` from its own datasheet PDF, each row
  citing the page and table it came from. Readers: Yageo RC chip
  resistors (sqrt(P x R) capped at the max working voltage), Murata GRM
  and Samsung CL MLCCs (checked against the part number's voltage code),
  Murata BLM beads (current and temperature only: a bead's datasheet gives
  no voltage, so it stays unrated), JST PH headers (the one multi-pin
  record filled: voltage between neighbouring contacts, current on every
  contact, mounting pads left out). A figure that disagrees with the part
  number or the record's abs_max is reported, not written; rows written by
  hand are kept, and a rerun changes nothing. Without `--write` it only
  reports. `--fetch` first fetches a datasheet the board lacks (the
  record's or parts.json's URL, through datasheet_extract's fetcher, paced
  per host with 429/503 backoff), saves it as parts/datasheets/<file
  name>.pdf with an index.json entry, and cites the URL; a suspect PDF is
  never read. The report marks each record rated or not_judged with the
  reason, and lists under `no_record` each parts.json line with no record
  to fill. Then rerun check_ratings: the filled parts leave rating_unrated.
- `scripts/sim_board.py --workspace <ws>`: ngspice on the board's own
  netlist, no testbench to write. Rails are sources, ICs open, every R, C,
  L, diode, LED, zener and recognised BJT/MOSFET in place (a dual, e.g.
  MMDT3904 or 2N7002DW, as its two units Q1A/Q1B), under four drive
  scenarios (default, every IC I/O low, high, running) plus a rail-ramp
  transient. Reports resistor overpower, cap overvoltage/DC bias, the Vout
  each FB divider sets against the rail it feeds, LED and GPIO currents,
  pins above their IC's supply (or above their own rating in
  reference/pin_ratings.yaml: CSA inputs, BMS AFE pins), MOSFET Vgs (too much, and too little to
  turn on: rerun at each rail's `min` in constraints), enable/reset RC timing, I2C
  pull-up limits, RC corners, crystal loads - and `known_unknowns`, every
  fact it could not decide (a Vref not verified, a Vgs rating not known).
  Each known unknown gets a datasheet answer or a stated margin in the
  review; pin what you learn with `--vref`/`--rail` or in
  `reference/regulator_vref.yaml`. An IC whose I/O runs from its own
  regulator rather than its highest supply (a USB-PD sink's VDDD) gets a
  row in `reference/io_supply.yaml` or `io_supply` in constraints, or the
  io scenarios drive its pins at VBUS.
- `scripts/sim_blocks.py --workspace <ws>`: one bench per functional
  block, read from the netlist: regulators (start-up, load step, loop
  phase margin), op-amp stages and filters (gain, bandwidth, noise),
  clamps (IEC 61000-4-5 surge, 61000-4-2 ESD) and power sequencing. A supply
  clamp gets the surge its connector states in constraints
  `surge.ports.<ref>`: `cable_m` (the longest cable; none up to 30 m for a DC
  port), `level_kv`, or `no_surge` with the reason. With nothing stated the
  surge is reported, not judged, and `surge_ports` in the report names the
  connector and the missing fact. An ESD
  strike lands at the connector, behind the series R or L before the clamp.
  `esd_ports` names that connector and the parts on the way; a fuse, a diode
  or a FET there is taken as wire (the most the clamp could see), and a clamp
  with no connector says why.
  `esd_upstream` gives the kilovolts each of those parts sees. A small chip
  resistor can arc over at that, so a pin passes only if it also passes with
  the part arced over; if only holding saves it, it is reported. Worst
  case or Monte Carlo over tolerance and temperature, all in parallel, in
  seconds. A vendor model is used where `reference/spice_models.yaml` has
  one, and its absence is said. A tantalum, electrolytic or polymer output
  capacitor's ESR comes from `ldo_caps` in constraints, its parts data or
  its value text (`22uF 16V ESR 0.8ohm`); with none of them the load step
  and phase margin are "reported, not judged". An output ceramic counts what DC
  bias and a 10 mV swing leave of it, by the maker's curves, for a part in
  `reference/mlcc_dcbias.yaml`. Any other gets a generic DC-bias curve and no
  loss for the swing, and the report names which. A buck's soft-start time and
  control mode come from `reference/converter_control.yaml`; without a row it
  gets 1 ms and peak current mode, and the report says so. A row can hold the
  control loop the chip's datasheet draws (`loop`). Without one the bench designs a
  network of its own, and the load step is no guide (`eng/sim/MEASURED.md`). An
  LDO's load step is no guide either: its loop is assumed at 300 kHz. For a part in
  `reference/ldo_load_step.yaml` the report says beside its own number the worst dip and
  overshoot the datasheet measured, and with what load, edge and capacitor. A buck in another mode
  (D-CAP2, constant on-time) gets no load step or loop number: the report lists
  them under `not_checked`. A boost that rectifies with its own diode has no OUT pin,
  so its output is found through the diode on its switch pin. A chip without a clock
  (PFM, the TPS61040) gets its output voltage and its place in the power-up order, and
  `not_checked` says where to look up its ripple, inductor peak and most load. For a buck
  in `reference/buck_load_step.yaml` or a boost in `boost_load_step.yaml` it says what the datasheet measured, beside its own
  number or under `not_checked`. `reports/sim_blocks.json` gives each
  block's margins; a failed bound is a finding, never a veto (exit 0). So is a board
  with blocks and none of them judged: declare the input rail `skipped` names under
  `voltages` in constraints, and run it again.
  The physics is in `eng/sim/` (see eng/sim/README.md).
- A part marked not fitted (KiCad's own flag, or a field such as `Variant` =
  `DNP`) is left out of `sim_board`, `sim_blocks`, `sim_inrush` and
  `check_observability`; their reports name it in `not_fitted`. Connectors, test
  points and solder jumpers stay, for their pads are there to probe or bridge. To
  judge the build that fits those parts, run on a netlist without the marks.
- `scripts/sim_inrush.py --workspace <ws>`: the board's load switches
  against a USB PD source (`lib/pdsource.py`: slewed steps behind a cable,
  a source that cannot sink, a hard reset). Same netlist model as
  sim_board, but the entry is the PD source and each switch's output is
  free: attach, the 5 V -> contract step at 0.5/3/30 V/ms with firmware
  off, firmware turning the switch on, and a hard reset with firmware
  still on, plus the FET's Vth corners. Reports the source current against
  the contract (an OCP trip and hard-reset loop), a switch that conducts
  with firmware off, Vgs transients, and each switch's peak junction
  temperature through its turn-on (`lib/soa.py`, the part's Zth from
  `reference/fet_power.yaml`). Declare the contract in constraints.json
  (`"pd_source": {"contract_v": 28, "contract_a": 5}`) or pass
  `--contract-v/--contract-a`; `--load NET=ohms` adds a regulator's input.
  A connector that brings power beside a signal (V+, data, ground) is plugged
  in too, the right way round alone; one that carries several supplies is
  listed in `inputs_skipped`. A battery behind a guard FET in its ground lead
  is plugged in between its own two nets, both ways round. A rail that only
  the entry feeds through a diode isn't held up while the entry is off.
  A USB-C entry is plugged in at 5 V, whatever the contract, and another
  connector on its net is an output unless constraints `hotplug.inputs` names
  it. A hand switch or a jumper on the way in counts as on; a push button, a
  solder jumper drawn open and a selector do not. An input on a net with no
  known voltage is named in `nothing_to_judge` or `not_judged`: declare the net
  under `voltages`. A pin whose data sheet gives only an allowed range is held
  to its top, as a warning (`hotplug_over_allowed`). A limit counts when the
  data sheet gives it to ground; one given to another pin (VDD + 0.3 V) is
  named in `known_unknowns`, for you to judge. The source plugged in is
  the net's `voltages` value; where that is the peak the net rings or clamps
  to, give the real supply in `hotplug.supplies`. The board is dead when the
  plug goes in: no other rail is held, and the FETs in `hotplug.gates_off`,
  which only a chip drives, are held off. In the other runs such a gate sits
  at its FET's source until the firmware is on, whatever voltage the
  constraints list for the net. A board with no USB has no contract: name the
  net its supply lands on in `hotplug.supplies`, and its current is judged
  only against a stated `pd_source.contract_a`. A header behind a fuse or a bead
  from a USB socket's net is an output too. An input nobody plugs into a live
  supply (a rail another board switches on, a terminal the guide says to wire
  with the supply off) goes in `hotplug.not_live` with the reason and the name
  of someone other than the author who agreed: its findings move to
  `hotplug.accepted`, numbers and all.
  When a plug-in rings a pin or capacitor over its limit, it tries the parts
  of `reference/dampers.yaml` across the entry (an electrolytic with its ESR,
  ceramics with a resistor, a TVS) and names the smallest that keeps every
  limit 35 % over the peak, or says none does (`hotplug.dampers` has each
  part's peak). Add a part there with its data-sheet values to have it tried.
- `scripts/check_power_path.py --pcb <pcb> --constraints <c>` (also in the
  verify suite): the current each pad -> track -> via -> pour chain carries,
  as a max-flow over the net's copper, with the min cut (the tracks and via
  barrels that limit it) named. Judged against `power_paths`
  (`[{"net", "from", "to", "current_a"}]`), each net's budget, and a USB PD
  input's contract (`pd_source`, or 3 A derived when a PD sink IC is on the
  board). Write budgets at the real current - a 0.5 A budget on a 5 A VBUS
  passes every piece check_current judges. It also warns (`input_unfused`)
  where a power input or a battery reaches a load with no fuse, PTC, eFuse or
  current-limited switch in series. A cut at a layer change is
  fixed with `scripts/zone_patch.py --pcb <pcb> --net <net> --region
  x0,y0,x1,y1 --vias N`: a solid PATCH_<net> zone over the pad with N vias
  down to the plane.
- `scripts/soa_check.py --fet <mpn> --hotswap --c 940u --v 28 --t-ramp 10m`
  (or `--csv` of a simulated t,vds,id; `--at 10m` for the SOA power):
  a MOSFET's peak Tj through one pulse, for a written margin.
- `scripts/mlcc_dcbias.py --workspace <ws> [--min-c NET=22u] [--max-c
  NET=10u]` or `--c 22u --package 0805 --rated 25 --vdc 5.2`: every
  ceramic's effective capacitance at its DC (`lib/mlcc.py`: the part's
  curve from `reference/mlcc_dcbias.yaml` by MPN, else a generic class-II
  curve, typical and low) and each rail's total, against a regulator's
  Cout floor and its ceiling (an LDO's maximum output C, counted with the
  caps behind a bead, choke or 0R, stopping at other rails: `rail_c_above_max`),
  and a pin's plain datasheet capacitor (LM5017 VCC 1 uF) kept under 70 % of
  its value at its DC: `pin_cap_dc_bias_low`.
  sim_board's DC-bias warning carries the same numbers. A parts.json row
  with no `refdes` reaches every part whose netlist MPN field is the same
  part (case, spaces, dashes and dots aside); a refdes row wins, and a row
  matching no part is listed under known_unknowns.
- `scripts/eng_calc.py <divider|fb|rc|led|i2c|crystal|ldo|holdup|rpower|copper|trace>`:
  the same formulas (`lib/engcalc.py`) for a margin a review writes down,
  so the number cites a command anyone can re-run.
- Sizing for the P8 checks: `eng_calc copper --power W [--dt C]
  [--layers 2|4] [--area mm2] [--bottom mm2] [--vias N --fp mm2
  [--drill mm] [--board mm]]` calls check_thermal's own theta-JA curve and
  via network (the area a rise needs, the theta of an area, or the vias a
  2-layer board needs once the pour saturates; the back pour must cover
  the pad hull `--fp` for the vias to count), and `eng_calc trace
  --current A [--dt C] [--oz N | --cu mm]` check_current's IPC-2152 width
  and the vias a layer change needs, so the architect's figure is the one
  the layout is judged by (copper-model parts in still air; a rating,
  datasheet theta, slug or heatsink entry replaces it).
- What check_thermal reads off the layout at P8, beyond the rise: a
  heatsink's `side` and `rect` (bare copper with the mask open under one on
  the far side, and holes that surround the part), `min_vias_in_pad`, a
  `min_vias` whose net has copper on no other layer, a `min_vias: 0` that
  hides a needed via array, parts that pass alone and fail on the copper
  they share, copper the part reaches only through a strip under 3 mm wide
  (it names the strip to widen), and a part over 60 C on the bench with no HOT legend within
  10 mm (`reference/constraints_schema.md`, `thermal`).
- RF boards' link budget goes through the same command:
  `eng_calc cascade --stage name:gain_db:nf_db[:oip3_dbm] ... [--bw --snr]`
  (Friis NF, gain, Te, IIP3, each stage's share of the noise, and the
  sensitivity), `rxsens` (kTB + NF), `detector` (a square-law diode
  detector's NEP, MDS and TSS from datasheet responsivity and Rv, or the
  ideal limit from Is), `pll` (a charge-pump passive 2nd-order loop
  filter: design from fc + phase margin, or the fc, phase margin, -3 dB
  bandwidth and peaking of the parts on the board) and `line` (free-space
  and guided wavelength, quarter wave, lambda/10, a length's phase and
  delay; microstrip eps_eff from the field solver with Getsinger
  dispersion at f), `lmatch` (the L-sections, Pozar 5.1).
- Matching networks: `pcb-flow rf_synth match --z R+jX@f | --s1p F --f0 ..
  --bw ..` gives every L-section and the pi/T networks for a loaded Q,
  snapped to E-series parts with 0402 parasitics, the return loss across
  the band before and after snapping, and an ngspice tolerance Monte Carlo
  with yield (`lib/rfmatch.py`, `lib/tolerance.py`). On the board,
  `check_rf_match` (P8) judges the populated network against constraints
  `rf_match` (the antenna's zin or s1p and the band): RL >= 10 dB. A power
  stage declares `z_target` with `z_tol_ohm` (an error when the populated
  network misses it) and `c_shunt` (a warning when the switch node's Coss,
  capacitors and copper leave the band).

Sidecars (`constraints.json`, `decoupling.json`, `parts.json`, schematic)
resolve from the board's own directory - keep them beside the board from P5
onward.

Phase is workflow position, NEVER a release certificate: ordering consumes
only the release attestation (`scripts/attest.py build|verify|disposition`,
recorded at `fab/attestation.json`) and `state.py resume` reports the derived
`release_disposition` beside the phase. The `order` recipe carries the rules.

**Know what the board does not know.** Each workspace keeps `ledger.json`
(`scripts/lib/ledgerlib.py`): every fact the design relies on - per BOM code
its stock, part match and lifecycle at JLC; per part its pin ratings, pinout
and footprint - as verified (source and date), failed, or unknown, and a rating
whose number came from the distributor, a capacitor's part-number voltage code
or Value field, a diode's part-number family (`reference/diode_vr.yaml`), or a
package table, with no datasheet read, as listed (`rated_from` says which). The checks
write it as they run (`stock_check.py` and `bom_cpl.py`'s live run,
`check_ratings.py` in verify, `cpl_verify.py` in dfm); a check that cannot
tell records unknown, never a pass. `ledger.py report --workspace <ws>` lists
the gaps; `ledger.py set ... --source` records one you checked yourself (`--force "why"`
over a suspect datasheet). Facts about a part that left the board
(swapped or removed refdes or LCSC code) show as `orphaned` in the report and
in `attest build`, never count as evidence; `ledger.py prune --workspace <ws>`
lists them, `--apply` deletes them. So do a check's rating, pinout or footprint
facts about a ref the board no longer buys (a DNP, board_feature or
customer_supplied line, or a hole, test point or fiducial), and every ledger
write drops those itself, naming them once on stderr; a fact set by hand is
kept, only ignored (#791).
Release refuses while any fact is failed or unknown. A listed fact passes and
`attest` names it, with a `rating_no_datasheet_read` warning saying how to read
the datasheet. Where a part has both, a listing that differs from the datasheet
by over 10 % gets a `rating_listing_disagrees` warning that says which number the
check used; `listing_survey.py <boards> [--corpus DIR] [--sample FILE]` measures the rate by
part class. A connector's listed voltage is often its dielectric withstand (1000 V AC), not its
rating (250 V), and LCSC sometimes serves another maker's PDF: read the rating row on the part's own sheet. Stock older than 72 h reads unknown, so re-run `stock_check.py --workspace <ws>` before the order.
`check_ratings` also warns `ldo_reverse_path` for an LDO whose VOUT limit follows VIN, with more
than 10 times as much capacitance on its output as on its input and no diode from output to input.
On a rail a unidirectional TVS holds (or a constraints `voltages` entry gives a `clamp_v`),
`check_ratings` judges each part at the TVS's breakdown max and at its clamping voltage, not at
the rail's nominal, and warns `rating_over_clamp` for a part the surge can break: pick a TVS whose
clamp sits under every part's abs-max on the rail, or parts rated for it. A capacitor within 15%
of the clamp, at the clamp level only, is info: its own surge margin covers it.

## Works first time, watches itself, brought up unattended

The person, 10-28: they give the spec; the Hive designs a product that
"will def work with appropriate contingencies"; they order it, plug it in,
run one script, leave it, and the Hive brings it up, revs the firmware,
tests it and pings them when it is ready. "This should be the flow for all
board designs." It is the default for every board that will be built,
scaled by you to the board - not a gate; record how far you took it
(`state.py decision`).

- **Design for it** (P2-P4): `reference/self-observation.md` - what the
  board can measure about itself for cents (rail dividers into spare ADC
  pins, status pins to GPIO, output loopback taps, a console), and the
  test API firmware offers. `scripts/check_observability.py --workspace
  <ws>` lists each rail as self / test_point / blind, each PG/FAULT/INT as
  watched or not, and what lights each LED; weigh it at P4 and P8.
- **Doubt it** (from P4 on, again after every change): `reference/doubt.md`
  - `scripts/doubt.py ask` puts the library's questions to the board, the
  agent (`agents/doubter.md`) adds its own, each with a check script, and
  `run` answers them all; `status` lists the fails and unknowns still open.
- **Review it before money** (P8-P9): `reference/first-spin.md` - one
  `domain-reviewer` per domain with fresh eyes, every margin a number,
  contingencies on the board where a margin can't be closed on paper, every
  blocker/major answered. `scripts/first_spin.py --workspace <ws>` lists
  what is still open and merges the tools wanted (file them to hive-pcb-flow).
  The same review, cold, on any board you hold (built, imported, after an
  ECO) when you judge it worth it: every finding names its fault class in
  `docs/failure-modes.yaml`, and `--briefs` drafts a hive-pcb-flow brief for
  each class no pcb-flow check caught, so each review leaves a check behind.
- **Bring it up** (boards in hand): the `bring-up` verb and
  `reference/remote-bringup.md`. `state.py bringup --results <file>`
  closes it with the measurements (`scripts/lib/bringuplib.py` schema);
  `bring-up-passed` and `proven` cite them.

## Run start / resume

**New workspace** (`full-run`, or `review` of an outside project): the recipe's
first steps are `check_env.py` (exit 0 required; on failure present its
remediation strings and stop) and `state.py init --workspace ~/dev/boards/<name>`
(the boards repo, `HWDE_BOARDS_ROOT`; pcb-flow holds no boards of its own), which
creates the workspace + standard subdirs there so gate commits work. Copy user
inputs into `brief/`. A numbered board's dir and KiCad project are `<PN>_<name>`;
`<board>` in a KiCad/fab file name means that (`{project}`); see `lib/boardreg.py`.

**Existing workspace** (a resume, or any verb with `--workspace`):
run `check_env.py` first, as at run start (exit 0 required). `state.py resume` is the only source of truth for where the run is. Re-run the
gates it reports `gates_stale` or `gates_freshness_unknown`; never redo a gate
that is passed AND fresh. Log the seam (`state.py log --event resumed`) and
re-enter at the next unmet gate or checkpoint. Open issues in status `fixing`
already have work orders on disk - re-dispatch those.

## The fix loop (uniform for every gate)

On gate fail (exit 1, result JSON has `failing` with coordinates):

1. `state.py budget --path fix_loops.<gate> --consume` - a counter, not a
   wall: `over: true` means this attempt is past the default (3). Judge
   whether the loop is converging (fewer violations, a new cause each round);
   if it is, go on and record why; if not, change approach (below).
2. `state.py snapshot --label pre-fix-<gate>-a<attempt> --files
   <board rel path>` (plus the schematic for erc-phase fixes).
3. `scripts/fix_dispatch.py --input <gate result> --board <board>
   --state <ws>/state.json --out <dispatch summary>` - clusters the
   failures and writes one work order per cluster
   (`log/workorders/wo-<id>.json`), each carrying its
   `reference/remediations/<kind>.md` paths, and registers each as an open
   issue. At P4 the fix target is the .kicad_sch - pass IT as --board (the
   flag accepts either; a not-yet-existing .kicad_pcb is rejected).
4. Spawn one `fixer` per order - orders inside one `parallel_groups` entry
   run concurrently; groups run in sequence (their regions overlap).
   BUT: the board file is single-writer - parallel fixers are safe only
   because place_edit/route_edit apply atomically; still serialize fixers
   that share a board unless their ops are disjoint by region. When in
   doubt, run them sequentially - correctness beats wall-clock.
   Mark issues `fixing` -> `fixed`/`escalated` (`state.py issue`).
5. Declare what the fix changed: `state.py edit --class <c>` (the domain ->
   class table is in `reference/recipes/fix-finding.md`).
6. Re-run the gate with `--workspace` - EVERY attempt records itself, fail
   and pass (the history is the audit trail, the input hashes come from it).
7. A fixer that regressed (new violations appeared): restore its snapshot,
   mark the issue `escalated`, continue with the rest.
8. Gate passes -> `--commit`, close the loop, proceed.

Special cases:
- `cleanup_regression` (route_cleanup exit 1): no cleanup it tried left DRC
  as good as before, so the board is as it was. Continue WITHOUT
  cleanup - optional by design (see Known limits).
- A fixer reporting `requires_pipeline_rewind` (schematic/library change
  needed after P5): stop the loop, present the tradeoff. Since T8 this is
  usually `add-part`/`swap-part`/`remove-part`, which preserve placement and
  routing - a true rewind to P4/P5 is the last resort, not the first.
- Silk findings: scripted fixes (silk_place.py, then silk_fix.py for what
  it could not place; place_edit add_text/move_text/set_text/silk_clear);
  pin-locked labels ONLY; footprint-INTERNAL silk stays librarian.

**Change approach** (the loop is not converging, or the fix is out of reach):
render the board (`scripts/render.py`), write a digest (what failed, what was
tried, the remaining violations with coordinates) and pick the next move
yourself - a different fixer tier, an upstream change (placement, part,
architecture), a cross-stage spawn. Record it (`state.py decision`). Only a
waiver of an error on a board that will be built, or a cost/feature trade, goes
to the person, as a packet (see "What is the person's").

## Design document (living, per-run)

At every checkpoint report (H1-H5) and once more at P10 close, run inline
`scripts/report_gen.py --workspace <ws>` -> `reports/design_doc/<board>-design-doc.pdf`
(phase-aware: sections not yet due render as pending stubs). NON-BLOCKING: on
exit 1/2 log `state.py log --event report_gen_degraded` and continue - the
report never gates the run. Filing the final doc (`--file`) and the P10
highlight and full documents: `reference/design-docs.md`.

## Board guide (owner-facing, per board)

After the `dfm` gate passes and the fab package exists (gerber zip, BOM.csv,
CPL.csv), and before the H5 order handoff, spawn `board-guide`. It gathers
its own facts (`guide_facts.py --render`, then the quote, schematic export and
`gen_cost.py` run cost that its `todo` names) and writes
`fab/<board>-guide.pdf` with the pdf-material-builder skill: what the board
does, the schematic, how to use it, the BOM, the cost, how to order it at
JLCPCB and what it cost to design. It never gates anything, but a full run is
NOT done until the guide exists: a build failure is reported at H5 with the
.tex path, never skipped silently. It sits beside the design doc.

## Run close - every board leaves the tools better (upkeep)

After the first pass builds the tools, each board that gets designed
improves them. So the last step of every run, before the order, is upkeep
(`reference/upkeep.md`): fix or generalise a tool this board used, build the one you wished you had or file it
(`gap: ...` issue on hive-pcb-flow), and write the lesson in LEARNINGS.
`scripts/upkeep.py draft --workspace <ws>` starts the record
(`log/upkeep.json`); `scripts/upkeep.py check --workspace <ws>` is the
run-closing check and exits 1 until the record names a tool improved or
wished for, each with a PR or issue that exists, and a LEARNINGS heading this
run added. A full run is not done while it fails; the partial-run verbs
(a single fix, check or report) are exempt, and nothing yet stops a run
from ordering without it: the agent runs the check. A new or reshaped tool names its general parent and
shows in `eng/CAPABILITIES.md` (`bin/pcb-flow capmap --write`;
`agents/tool-reviewer.md` has the rules). Across boards, `agents/gap-miner.md`
ranks what is still missing and `agents/requestion.md` questions a tool that
exists.

## Human checkpoint presentation format

Digest + artifact, never raw logs. Message shape:
- What phase or task completed and what the artifact is (one line).
- The digest (<= 10 lines, numbers first: gate counts, cost, key choices).
- The files to look at (render PNGs, schematic PDF, the design-doc PDF,
  quote table) as paths.
- The specific question(s), each with a recommended answer - or "none: going
  on" when nothing in it is the person's.
- A schematic or a board in it: run `ignored_list --pro X.kicad_pro` and
  put its list in the message: the rules this board switches off, each
  with its reason, the excluded violations, and the parts with no name on
  the silkscreen. A clean ERC or DRC count says nothing about a rule set
  to ignore.
- A parts list or a schematic in it: run `parts_list_check LIST.csv --boards
  N --sch ROOT.kicad_sch` first, on the list as the person will see it (any
  CSV with a refs column and a JLC code column). It reads what JLC can sell
  today, which can be below the stock it lists, and each part's pin pitch
  against its footprint. Exit 1: fix the pitch findings before showing
  anything, and for a part JLC can't supply put its offers to the person in
  the order printed (hand soldering first when the package allows). Never
  write that every part is in stock unless it exited 0 on that list today.
  With a netlist, add `--netlist ROOT.net --constraints constraints.json`
  (or `--supply-v V`): a clamp on a connector line that conducts below the
  board's supply, where the pin behind it is protected to more on its own,
  is a finding to fix before the schematic is shown.
Then carry on (H3's scores hold routing and H4's answer the order, below). Record an answer
when one comes: `state.py human --checkpoint <n> --status approved|rejected
[--note ...]`; a rejection loops the phase with the person's notes as new
constraints (and a rejected H4 vetoes release).

## Picture stops (H3 and H4)

The gates say whether a board is legal, which is less than good. So a board has
to be good at two points, and the person gets pictures at both:

| Stop | When | What opens it | What waits |
|---|---|---|---|
| H3 | gate `place` passed, no routing yet | every score of `place_judge.py` passes | `state.py set-phase` into P7 or later |
| H4 | gate `drc_routed` passed; as early as that, not after P9 | the person's answer | the order (`task_router.py`, `order_submit.py`) |

**At H3 nobody waits for the person** (they said on 2026-12-23 that they have
no time to judge a layout and will look afterwards). `picture_stop.py` runs the
judge, writes `judge.json` and `map.png` beside the pictures, and puts the
scores in the message. Send it and go on to routing if they pass. If one fails,
fix the placement; if one is `unjudged`, state what it needs in
`constraints.json` (`placement.judge`, `thermal`; `reference/constraints_schema.md`)
with its real source. Never write a number in just to make a score pass. Any
edit to the board or its constraints means judging again. What the scores mean
is in `agents/placement.md`, stage 4.

The person can still say no, at any time. Their no outranks the scores: routing
is held until each mark is closed with what it became, the board has changed,
and the new one passes. If routing had started, go back to placement.

1. `picture_stop.py --workspace <ws> --checkpoint 3|4` draws the front, the
   back and 3D views with a lettered grid and numbered spots worth a look, and
   writes `log/stops/<n>/message.md`, which ends with the picture set's number.
   Send the pictures and that message as they are: plain words, no gate names,
   except at H4, where it quotes `routed.py`'s line near the end. If that says
   NOT ROUTED, never call the board routed when you send it.
   Fix any `warnings` it prints (an unfilled pour) first. (`--pcb B --out DIR` draws any board without
   recording a stop.)
2. Record what they said, one `--mark` per thing they pointed at, in their
   words: `state.py human --checkpoint 3 --status approved|rejected
   --shown <picture set number> --note "<their answer>"
   --mark "C4: why is this so far from the chip"`. The number is the one on the
   pictures they answered; an approval of an older set is refused. Only the person's own answer
   is an answer; never record one for them, at H3 either: the scores open it without one.
3. Each mark opens an issue, and a no without a mark opens one from its note. Fix it, then close it with what it became:
   `state.py issue --id <id> --status fixed --became "<the check, rule or
   constraint that catches it next time>"`, or why it can't be one. Open marks
   hold the release.

An answer belongs to the board in the pictures. Moving, turning, adding or
removing a part, a changed outline or cutout, a new route, layer change or via,
a much wider or narrower track, new zigzags or stubs on the same path, or a
reshaped pour asks for a new look. A nudge under a millimetre, a slightly wider
track or a tidier version of the same path doesn't (the thresholds are in
`scripts/lib/stoplib.py`). An approval with no
pictures behind it is refused. At H4 with nobody to ask (a bench or a dry run), use
`--status skipped --note "<why>"`: it lets the run on and stays in the history.

### Pictures between the stops

The person likes watching a board grow (2026-12-23: "good behaviour and would
be nice to be encourage for future boards snd engineering work"). So post one
picture as each step lands: schematic, placement, the pairs, the escape, power,
the rest of the routing, each simulation. These are not stops: nobody answers
them and nothing waits.

- `picture_stop.py --pcb B --out DIR` draws the whole board. When the step is
  one area, crop to it and show each layer that matters side by side.
- `render.py B --views iso --ray --out-dir DIR` draws the board like a photo,
  beside KiCad's own picture of the same view. Send that one once the parts are
  on; look for faults in KiCad's. It needs a graphics card and KRB-Renderer
  (docs/tools.md); without them, send KiCad's.
- With it, in plain words: what was done, what to look at in the picture, what
  was checked with its number, and what is NOT checked yet.
- If you change something they have seen, say so in the next post, with a picture
  of what changed: `board_diff.py REV B --out-dir DIR`, REV being the commit
  they saw. Read its list first, for changes you did not mean to make. It needs
  Kelvin (docs/tools.md), and it does not show net classes or design rules (the
  .kicad_pro): name those yourself.

A recipe's `human_hold` is the ceremony dial for edits outside a full run:
0 proceed silently, 1 record a decision line, 2 summarize at the next
checkpoint, 3 the person sees it before an order.

## Agent spawn template

A role runs as a helper agent. In the Hive that's `hive agent spawn --role
worker --brief @<file>`, with the file holding what's below. Its account
comes back to you as a message, and its files land on its own branch for
you to take, so give it the workspace paths to write. If your harness has
its own in-turn helper (a subagent tool that shares your checkout), use that
instead for short read-and-report roles: it's faster and its files are
already yours. Either way, every spawn's brief contains exactly:
1. The role prompt file content (`agents/<role>.md`).
2. The workspace-relative paths it needs (inputs + where outputs go).
3. Its assignment specifics (which block/sheet/interface/work order).
   For P3/P6/P7 spawns: run `scripts/knowledge.py --select --workspace
   <ws>` and paste its `prompt_block` here - deterministic knowledge
   retrieval keyed by the P2 block list + P3 packages (empty = omit); the
   workspace's VERIFIED research records ride along, drafts never do.
   P3 starts while P2 research is open: save its select with `--out`, and
   at the P2 join (every P2 task closed, coverage re-run) `--select --since
   <that file> --phase P2` names the new, changed and dropped records.
   For a researcher spawn: paste the task's brief (`research.py open` /
   `research.py brief`); design and fixer agents get no web tools, ever.
4. Termination: "return the output contract; do not start other phases'
   work."
5. Log it: `state.py spawn --role .. --model .. --phase ..`.
Reviewers (`schematic-reviewer`, `verify-reviewer`) get FRESH context -
never reuse a generator/router conversation for its own review.
Before the fresh `schematic-reviewer`, run `scripts/review_pack.py <board
dir>` (about 1 s, in the foreground) and spawn the reviewer as soon as it
exits, never in the same message (two calls in one message run at once,
and the reviewer would start before INDEX.md exists): the pack renders the
schematic PDF and its pages, writes the netlist, netlist_audit and
check_calcs reports, a netlist table, the datasheet text and the
failure-mode ids, and lists them in `reports/review-pack/INDEX.md` with
each file in `brief/` and `requirements.md`: the reviewer holds the netlist
to what was asked for, not only to what P0 wrote down. The reviewer
reads the pack and does not re-run it (D6o: on usbc_ldo the
reviewer was the longest serial step of P4, 3 to 10 min, most of it spent
finding and re-running these inputs). The reviewer runs in the background
BESIDE the sim legs, never behind a sim fix loop; a part a sim finding
changes later gets a `DELTA: <refs>` review once the full reviewer has
returned (reference/recipes/full-run.md P4).

Wall time (D6): never block on one agent while another chain could move.
While any background work is open (P2 research tasks, P3-exit researchers),
spawn every other agent in the BACKGROUND too, and act on each as it
returns: a researcher's return spawns its second reader at once, a second
reader's REVISE goes straight back to its researcher, a part-sourcer's
return spawns the datasheet-extractors AND the librarian in the same
message. The lead librarian pulls once and returns one `verify:` line per
footprint file. When it returns, spawn one per-part librarian (`PART:
<footprint> <ref>/<lcsc>,...`) per `verify:` line in one message: at most
one per footprint. Also spawn one for each `waiting:` part whose extract
has landed by then. Each later extractor's return spawns that part's
per-part librarian, at most one per footprint: a footprint whose librarian
is running is checked again after it returns. While the lead runs, queue
per-part spawns until it returns; the lead's held batch goes before any
per-part spawn queued behind it. Per-part librarians run in parallel and never write
the shared `aiee.kicad_sym`, lib tables or `parts/parts.json`. Only the
lead writes those, and it pulls with `lib_pull`, which rewrites footprint
files across the library. So never two leads at once, and never resume the
lead while a per-part librarian runs. Hold the `lead:` lines, `resource:`
re-picks and RE-CHECK `CHANGED:` parts, then resume the lead with all of
them in one batch once the per-part librarians in flight have returned.
Spawn per-part librarians for the `verify:` lines it returns: a re-pulled
or new part is checked again. After the last extractor and the last
per-part librarian return, the lead runs a final `lib_pin_types`
(agents/librarian.md "Lead and per-part librarians"); a first-pass
extractor's return for a regulator, amplifier or analog-input part also
spawns that part's early `sim-analyst` (full-run "Simulation legs"). No
librarian waits for the whole set (agents/librarian.md). A librarian
`resource:` line goes to the part-sourcer, a `re-extract:` line to that
part's extractor; `--screen` and `set-phase P4` wait until no librarian
`verify:`, `waiting:`, `lead:`, `re-extract:` or `resource:` line is open,
every per-part librarian has returned, and so has the lead's final
`lib_pin_types`. A foreground part-sourcer or
librarian holds every research hand-off behind it (measured on a usbc_ldo
run: 4-7 min). Bookkeeping (`state.py spawn`/`decision`, digests,
`set-phase`) rides in the SAME message as the next spawns, never alone
before them, one Bash call per phase's batch.
Waiting on background agents: a return reaches you only when your current
tool call ends, so a foreground `sleep 280` holds every return behind it
(measured on a usbc_ldo run: five sleeps of 150-280 s ran 1-3 min past the
returns they waited for, about 8 min of P3 idle). With background agents
open and nothing else to do, wait in steps of `sleep 30` at most (an `ls`
of the expected outputs may ride in the same call) and act on each return
at the next step; never a fixed multi-minute sleep. The 30 s is the whole
tool call, not each pass of a loop: `for i in 1 2 3 4; do sleep 25; done` is
a 100 s sleep and holds returns just the same (a later usbc_ldo run made 12
such calls, 21 min of waiting). No tool call that blocks past 30 s in
total: no `for`, `while` or `until` loop of sleeps, `tail -f`,
`inotifywait` or bare `wait`, even one that breaks on an output file: the
agent may return without writing it.

Spawn tiers (the default per role; escalate one tier when a role must
overrule its inputs, never silently downgrade):
| opus/max | router (novel board; proven-chain re-run: sonnet/medium), learner (owner-present teaching) |
| opus/xhigh | architect, placement, schematic-reviewer, verify-reviewer, domain-reviewer (first spin, one per domain), doubter (a board's own questions, a check for each), requirements-analyst, researcher (coverage-gap research; the ONLY role with web tools, allowlisted, acquisitions through research.py fetch) |
| opus/high | schematic-block (thin root-stitch: sonnet/high), research-interface-spec, research-power-architect, sim-analyst, fixer (copper/route), research-second-reader (fresh context; refutes or verifies a task's records), checklist-verifier (fresh context; rules a blinded checklist packet with planted faults, `checklist_verify.py`) |
| sonnet/high | research-component-scout, research-reference-design, part-sourcer, datasheet-extractor, coverage-mapper (schema-forced record->slot edges at P2/P3 exit), board-guide (owner PDF at P9 close) |
| sonnet/medium | librarian, fixer (silk/sch/parts/fab), placement (backward-edge re-spawn) |
| inline-default | board-setup, ordering, dfm (spawn = exception path) |

The tiers name Claude models because that's what upstream measured; the
opus/max and opus/xhigh rows and schematic-block were measured on Fable and
hold that tier's Opus substitution, not an Opus measurement. A helper
runs on whatever model the Hive routes it to, or your harness lets you pick,
so read a tier as how much reasoning the role needs: ask for that model when
you can choose, and record what it actually ran on with `state.py spawn
--model`.

Fable is your call per spawn, not a tier. Give a spawn Fable when you judge
it needs it (for example, an Opus attempt at the same step on this board fell
short, or it is the board's hardest call) and say why in the ledger:
`state.py spawn --role .. --model fable --phase .. --note "why"`. Fable one
effort step below a row's Opus effort counts as that row (fable/high for an
opus/xhigh role). No role requires Fable and none forbids it. Its input and
output rates are 2.5x Opus's (reference/model_prices.yaml): Fable given to
every reviewer by habit spends a large share of a run's usage there.

Model availability: if a tier's model is unavailable to the session, substitute
the nearest available model one effort step UP and record the substitution in
the spawn ledger. Never silently drop to a weaker tier.

## Known limits (be honest about these)

- No full-wave solver: impedance is impedance.py's 2D quasi-static field
  solve (no dispersion, no loss), SI checks geometric. Multi-GHz serdes is
  out of scope; say so if a brief asks.
- RF laminate at JLC: 2-layer RO4350B only (stackups `JLC_HF2_RO4350B_*`,
  jlc_capabilities.yaml `materials`). RO4003C and Rogers + FR-4 hybrids are
  not sold there and are refused by name; JLC sells no impedance control on
  the HF line, so its widths are pcb-flow's own solve at design Dk 3.66.
- JLCDFM and payment are human steps by design (no public APIs).
- kipy/IPC is the KiCad-11 migration target; this pin drives SWIG bundled
  python via the edit scripts - never bypass them.
- route_cleanup's V13 dangling-pass defect was root-cause-fixed at T6. Its
  one live run since (bb-amp, 2L pour) was 0 ops with DRC unchanged, so the
  fix is still unexercised on real dangling geometry: run it dry-run first,
  inspect, then live - no longer a blanket skip on 2L pour boards.
- Residual check blind spots are trigger-indexed in
  reference/remediations/<check_id>.md (viasless pour-channel disclosure
  stays a router duty; drill classes closed at T6 by drill-aware floors).
- The outline is editable after P5 (`board_edit.py --outline WxH|fit|keep`,
  verb `resize-board`): place against a provisional outline, then `fit` to
  the placement. It never clips - anything the new edge would push off the
  board or bring inside the fab edge clearance refuses, listed.
- Fab floors (.kicad_pro rules + ERROR severities) come from
  lib/fabfloors.py; netclasses split per required width (T1).
- board_update re-nets a surviving part's pads (mode rewire_pad) only where
  no track or via touches them - an unrouted board, or pads not yet routed.
  A rewire or net rename on ROUTED pads it refuses (dry-run exit 1,
  `plan.unsupported[].routed_pads`): that is a schematic + re-route job, not
  surgery. Its region scan for added parts is front-side only. A part whose
  footprint was wrong (pad numbers, pad shapes) is re-padded in place with
  `part_repair.py` (`swap_fp` from the fixed library, or `renumber`): it rips
  the copper round the part, re-routes the nets and keeps it only if no net
  gains an island, DRC is no worse and no violation is new near the part.
- order_quote figures are estimated:true; the JLC cart is the only real quote.
  The parts are the exception: `price_table --bom fab/BOM.csv --boards N`
  reads JLC's listed price for each one, with no account, and links its page.
  It buys JLC's attrition extras and placement minimum too, from the catalogue
  record; nobody has compared that count with a paid cart yet.
- JLCPCB Open API: PCB ordering only - there is NO assembly/PCBA API
  (BOM/CPL ordering stays the JLC web flow), and 4-layer boards are the
  web path (`--api-create` guards on layer count). copperWeight as a
  string is accepted (live, 2026-07-29). The API carries no tracking
  number and no delivered state - status 5 Shipped is the end of its
  ladder, so boards-in-hand comes from the owner. JLC Balance payment
  mechanics are still unverified (fail safe, before money).
- Sim legs: SPICE covers analog fragments only (digital pins = datasheet
  stimulus models; buck switching NOT simmed - no vendor models by
  policy); sim_board's ICs are open circuits and its I/O drive is an ideal
  source behind 25 ohm, its discretes generic models (LED Vf from
  parts.json or a colour table, BJT BF=100, MOSFET level 1 at the
  part's threshold); check_irdrop injection is worst-case unless source_ref/sinks
  declared; check_pdn_z's segmented planes (#498) leave out fringing and vias between
  the planes, and a ragged pour may not converge (it warns); its VRM and
  package/die models are class defaults (flagged `assumed`) unless the
  constraints power entry gives `vrm` / `package` or reference/pkg_pdn.yaml
  has a verified row.
