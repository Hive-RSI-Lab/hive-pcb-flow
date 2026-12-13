# eng/ — the domain-neutral engineering core

Calcs, the design ledger and the solver interface. **eng/ never imports
KiCad, `scripts/`, or anything about boards**; pcb-flow reaches it through
thin adapters. `eng/tests/test_eng_boundary.py` checks this
rule on every run.

```
eng/units.py          parse_value (schematic values), num (calc args: "4k7", "1%", "570kHz"), E-series
eng/calcs/            deterministic calcs, dict in, dict out, each with @calc(name, parent=, source=)
  _registry.py        calc(), run(), run_json(), describe(), names()
  power.py            buck boost comp_type2 fb uvlo softstart inrush rail_input ldo holdup battery bootstrap
  analog.py           divider rc antialias shunt led_r ntc bjt_switch opamp gate_drive
  protect.py          fuse tvs hotplug thermal
  digital.py          i2c crystal
  mech.py             cantilever bolt_preload (the non-PCB proof)
eng/ledger.py         the design ledger (eng-ledger/1): load, check, fill; calc and sim entries
eng/sim/              solver interface, backends and benches (pcb-flow-design-sim)
eng/tolerance.py      tolerance analysis: EVA, RSS, corners, MC (pcb-flow-design-sim)
eng/mutation.py       seeded-fault bench, eng-mutation/1 (pcb-flow-design-schem)
eng/contracts.py      interface contracts on a terminal graph (pcb-flow-design-schem)
eng/tests/            eng's own tests: worked examples from data sheets and textbooks
  test_eng_mech_job.py a 3D-printed enclosure's ledger (data/mech_lite_box.*): the non-PCB user
```

**A calc** is a pure function of numbers returning a dict of numbers. It
names its *parent* (the general law it is a case of: "volt-second balance
of a switched inductor") and its *source* (the document whose worked example
its test reproduces, with revision and equation numbers). Results whose name
ends in `headroom` or `_headroom_*` are margins: `>= 0` passes.

```
python3 scripts/eng_calc.py list                       # every calc, params, parent, source
python3 scripts/eng_calc.py calc buck vin_max=28 vout=3.3 iout=3 fsw=570k
echo '{"calc":"fb","args":{"vref":0.8,"r_top":"10.2k","vout":3.3}}' | python3 scripts/eng_calc.py json
python3 scripts/eng_calc.py ledger fill design/calcs.yaml   # write results and margins in
```

**The ledger** (`eng/ledger.py` has the schema) records every chosen value
with the requirement, the calc and its args, the result, the limits and their
margins, and the target (a refdes, or any named quantity) it sets. `check()`
reruns it against the design's actual values and fails on a required value
with no entry, a drifted value, a negative margin or a value off its calc;
an entry may override them with `decision: override` and a written
reason (`overrides:` narrows it to named kinds; a broken limit is
covered only when `override_keys:` names its key, so a limit that breaks
later fails again). The calc must see every
target it sets (an `"@T"` arg that moves a limited result, or a `from:`
result with `tol` up to 0.2), an entry must be able to fail (a limit, a
headroom result or a `from:` tie), and any result key named `headroom` must
be >= 0 unless a limit on it gives its own min. A value fixed by a table or
a rule goes under `fixed:` with its `why`, as a mapping (`{C1: 47u}`, drift
checked). An entry backed by a solver says `sim: NAME` instead of `calc:`;
`check(..., sim_runner=)` reruns it; without a runner it is an error unless
overridden with a reason, and that override covers only the rerun: the
recorded result still has to meet its limits. Targets are bare names (`R6`, `beam.h`). pcb-flow's
adapter is `scripts/check_calcs.py` (`design/calcs.yaml` and
`design/calcs.d/*.yaml` beside the board or the netlist, or one level up;
supply caps of 1 uF or less need no entry, bulk caps above it do).

**Adding a calc**: put it in the module for its field (or a new one listed in
`_registry._load`), the most general form that is still exact; pin its test to
a published worked example (`eng/tests/test_eng_calcs.py`), say in the
docstring which equations it implements. A pcb-only helper (a footprint's
rating, an LCSC string) stays in `scripts/lib/engcalc.py`.
