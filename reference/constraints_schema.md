# constraints.json - the merged, machine-readable constraint set

Written at P2 by the architect (from P1 research fragments), placed next to the
board (`kicad/constraints.json`) at P5. Every key is optional: a script whose
key is absent no-ops cleanly. Net names must match the FINAL netlist names
(local-label nets carry a leading `/` like `/MCO`; power nets are bare: `+3V3`,
`GND`, `VBUS`).

Keys starting with `_` (`_comment`, `_why`) are comments, allowed at every
level. `"note"` and `"notes"` are prose on any entry or object section,
except where the consumer stops on a key it does not know: `planes[]` and
`teardrops` take neither, `length_groups[]` takes `note` only.
`scripts/constraints_lint.py` holds a file to this page: a key it does not
know warns (consumers ignore it), a close misspelling of a known key is an
error, and a `<word>_note` or `<word>_notes` key is never taken for a
misspelling but still warns. `tests/test_constraints_consumer_keys.py`
fails when a checker reads a constraints key that this page or the lint
does not know.

Consumers per key (script -> phase):

```jsonc
{
  // sim_run board_params: distance to the reference plane in mm
  // (h_mm or h) and relative permittivity (er or epsilon_r).
  // F.Cu and B.Cu can each replace the global pair. Without a complete
  // pair the explicit board stackup is used. No assumed FR4 defaults.
  "stackup": {"h_mm": 0.2, "er": 4.3, "B.Cu": {"h": 0.18, "epsilon_r": 4.2}},
  // check_return_path (P8), rules_gen impedance (P5), planes_gen (P7 -
  // every referenced plane net/layer is guaranteed a pour)
  "high_speed": [{
    "net": "/USB_DP",
    "reference": "GND",              // or {"F.Cu": "GND", "B.Cu": "+3V3"}
    "k": 3,                          // corridor = k x trace width (default 3)
    "t_rise_ns": 1.0,                // sets return-via radius + stitch pitch
    "data_rate_mbps": 10000,         // check_via_stubs knee (also on diff_pairs)
    "f_max_ghz": 6.0,                // check_via_stubs knee, RF nets (also on rf)
    "return_via_radius_mm": 2.0,     // fallback when t_rise_ns absent
    "impedance_ohm": 50,             // optional; rules_gen reports the outer
                                     // microstrip width (impedance facts) and
                                     // writes a track_width rule per inner
                                     // stripline layer (pours above + below
                                     // in "planes"); no netclass, the board
                                     // keeps its own (RF boards)
    "z0_ohm": 50,                    // check_return_path, over a hatched
    "z0_tol_pct": 10                 // plane only: the line's Z0 estimated
                                     // from the hatch's fill must be within
                                     // tol of z0_ohm (else impedance_ohm);
                                     // a miss warns as hatch_impedance
  }],

  // check_current (P8), rules_gen per-net width rules (P5),
  // route_critical power routing (P7), place_anneal rule term (P6),
  // check_pdn decoupling inventory (P8)
  "power": [{
    "net": "+3V3", "current_a": 0.4, "dt_c": 10, "via_amps": 0.5,
    // overrides reach track segments, via clusters AND pour necks (T2).
    // Neck nuance: a neck is re-tested against an override only after it
    // FAILS at the full budget (a higher override never tightens a neck).
    "overrides": [{"near": [118.5, 108.0], "radius_mm": 5, "current_a": 0.2}],
    // pulse (check_current, #2093): the rail's current comes in pulses.
    // Optional here and on an override; current_a is the peak and equals
    // peak_a, since the voltage-drop and connector readers take the peak
    // from it. Copper and vias are judged twice against dt_c:
    // IPC-2152 at rms_a, and one pulse of peak_a for width_s with no heat
    // leaving the copper. rms_a is over the whole cycle at the fastest
    // repeat rate the board allows, so say in `source` what limits that rate
    // (a charger's current limit, firmware alone, a measurement). An error
    // without a source, with rms_a above peak_a, or with a figure of 0.
    // rules_gen sizes the rail's DRU width the same way. The placer, the
    // router and power_width still plan for the peak, so they ask for more.
    "pulse": {"peak_a": 0.4, "width_s": 0.025, "rms_a": 0.15,
              "source": "U3 current limit 0.15 A avg, LED driver ds p. 9"},
    // plane_fed (T2): the rail's trunk is a plane - every via is a leaf tap,
    // so via-count/track findings outside override regions downgrade to
    // advisory WARNINGS (extras advisory:true); override regions stay ERROR
    // at their declared current (regulator feed taps). Pour necks stay ERROR
    // at the full budget. No zone fill on the net -> error plane_missing.
    // Inside a plane_fed override a leaf tap (a stub off the plane to its
    // own parts) is judged at its loads' bound, not the override current:
    // a declared load, a chip resistor's bound, or by KCL a two-net part's
    // other net's entry (the largest current_a or override there; 0 or
    // less, or not a finite number, bounds nothing). So a wrong loads value
    // or an understated other-net entry weakens the override too; the
    // leaf_branches record (and a stub error) names each KCL bound in
    // kcl_from [{ref, net, current_a}]. Unknown loads, unbounded parts and
    // caps over 1 uF with no ripple figure keep the override error; caps of
    // 1 uF or less are check_decoupling's (facts.unjudged).
    // rules_gen sizes a plane_fed rail's tracks (DRU width + net class) for
    // one tap, not current_a: tap_current_a, else via_amps, else 0.5 A. So
    // declare the rail's REAL current and its pour in "planes"; rules_gen
    // warns when a plane_fed net has no plane there.
    "plane_fed": true, "tap_current_a": 0.5,
    // loads (check_current): per-part current in A. A branch via, track or
    // neck is judged at the sum of the declared loads past it, so a star of
    // three 1 A loads on a 3 A rail needs 1 A per branch, not 3. An
    // undeclared part (other than a sense-pin tap, a chip resistor or a TVS
    // or Schottky that only guards a rail with a capacitor across it, which
    // are bounded) may draw the whole budget, so its branch is judged at
    // current_a: declare loads before widening branch copper.
    // check_power_path judges the branch to a listed part at its load too.
    // netlist_audit (ldo_dropout) picks a linear regulator's dropout row by
    // the sum of its output rail's loads.
    "loads": {"U402": 0.12},
    // max_v (netlist_audit rail_no_ov_cutoff, sense_idle_branch_high and
    // fb_dac_fails_high, #1639, #1662): the most volts the parts on this rail take, from their
    // datasheets or the module's specification.
    "max_v": 3.465
  }, {
    // A buck's switch node (#924, #923 point 6). "min_width_mm" is a width
    // floor for any power entry: rules_gen lays max(IPC width, min_width_mm),
    // never less. "switch_node" (true, or an object) makes rules_gen emit
    // aiee_sw_novia_<net> (no vias), aiee_sw_layer_<net> (tracks only on
    // "layer", default the switch pin's side, else F.Cu) and one
    // aiee_sw_away_<net>_<ref> clearance of "keep_away_mm" (default 1.0)
    // per ref in "keep_away" (exact refs; a wildcard is refused).
    // route_critical lays switch nodes before every other power net.
    // With --pcb, a declared node with no SW/LX/PH pad is warned; an
    // UNDECLARED net on a regulator's switch pin listed in
    // reference/switch_nodes.yaml gets a width at that part's rating (dT 60)
    // and a warning to declare it; an unrated switch pin is only warned.
    // check_pdn skips a "switch_node" entry by itself (#1576): a switch
    // node carries no decoupling, so its "pdn": false is no longer needed.
    // Optional "max_length_mm" (long side of the bounding box of the net's
    // copper) and "max_area_mm2" (its copper area, summed over layers):
    // check_current warns switch_node_size over either (#1581).
    // Optional "hot_loop": the parts the fast switching current circles
    // through (a buck's input capacitor and its switches). check_return_path
    // wants ground copper on the next layer under all of their pads
    // (power_loop_no_plane, #1631); an inductor is judged without it.
    "net": "/LX", "current_a": 0.6, "min_width_mm": 0.5, "pdn": false,
    "switch_node": {"ref": "U3", "layer": "F.Cu",
                    "keep_away": ["MK1", "U5"], "keep_away_mm": 2.0,
                    "hot_loop": ["C12", "U3"]}
  }, {
    // Kelvin sense taps (#936, check_kelvin). "sense_pads" maps the pad a
    // sense line starts on (a feedback divider's top, a regulator's SENSE
    // pin) to the pad it must read, both as REF.PAD on this net. The sense
    // line must run on copper of its own from one to the other: a pour,
    // another pad, or a power track or via it touches before it gets there
    // is where it really reads (sense_tap_off_pad, with the mm from the
    // pad); no copper of its own to the pad is sense_tap_missing; a pad not
    // on the board or not on this net is sense_tap_bad. The power track and
    // the sense track may both end on the named pad. Two keys that name the
    // same tap (a divider's top resistor and its feed-forward capacitor)
    // are one line, so each may run through the other's pad; a pad on the
    // line that is not declared is a join. route_critical honours
    // it (#1043): the rail is routed with the sense pad left out, then the
    // sense line is laid on its own and the pour kept off it. Its width
    // (#1042): the line carries the divider's or SENSE pin's microamps, and
    // the regulator notes ask for a short, thin trace (TI SNVA721A section
    // 2.5; LMR33630 SNVSAN3F section 10.1), so rules_gen's
    // aiee_sense_width_<net> rule lets the tracks route_critical lays (and
    // marks with an aiee_sensew_* area) run at the fab minimum, and
    // check_current bounds the declared sense pad's part at 1 mA.
    "net": "+5V", "current_a": 2.0,
    "sense_pads": {"R113.1": "C114.1"}
  }, {
    // Output-capacitance floor (#1067, mlcc_dcbias). "min_cout" is the
    // EFFECTIVE capacitance, in farads, the rail must keep at its DC: the
    // regulator datasheet's minimum Cout for stability (TPS7A20 SBVS338H:
    // "Effective output capacitance of 0.47 uF minimum"), or a hold-up
    // budget. mlcc_dcbias derates every ceramic to ground on the net
    // (lib/mlcc.py, typical and low curves) and sums them: under the floor
    // on the typical curve is an error, only on the low curve a warning,
    // and each part keeping less than floor / the nominal total is named.
    // Without it, a regulator's verified pin_requirements row with
    // `effective: true` gives the floor; a regulator-fed rail with
    // neither is listed under not_judged. --min-c NET=F overrides both.
    // "max_cout" is the matching ceiling (#1912): the most EFFECTIVE
    // capacitance, in farads, the rail may carry (LP5907 SNVS798Q:
    // output capacitor range 0.7 to 10 uF; the datasheet does not say
    // the max is effective, reading it so is lenient). mlcc_dcbias sums every ceramic on the
    // rail and on nets joined to it through ferrite beads, inductors and
    // <=1 ohm resistors; over it (beyond 0.1%) is rail_c_above_max, an
    // error, and a rail whose DC is unknown gets a warning instead. The
    // pin_requirements row's `max` gives it when absent; --max-c NET=F
    // overrides both.
    "net": "+1V8", "current_a": 0.2, "min_cout": 15e-6, "max_cout": 47e-6
  }, {
    // width-only entry: "pdn": false opts a net OUT of check_pdn's
    // decoupling inventory. Use for nets declared solely so rules_gen sizes
    // their trace (e.g. the raw-input stub BEFORE a reverse-polarity
    // element) - nothing decouples them by design.
    "net": "/VIN", "current_a": 0.3, "pdn": false
  }],
  // Net names must match the board exactly. A sheet-local net carries the
  // "/" prefix (`/VBUS_C`, not `VBUS_C`); a bare name stops check_current
  // with "power net ... not on board". The same goes for a zone or
  // .kicad_dru rule pattern: "GND" does not match `/GND`.
  // Behind a fuse, set current_a to what the fuse lets through (about
  // 0.3 A behind a 0.35 A PPTC), or check_current and the rating checks
  // fail on the fuse. The nets before and around the fuse (a fused input
  // node with no IC on it) take "pdn": false; check_pdn's error on such a
  // net says so. A "switch_node" entry needs no "pdn": false.
  // check_irdrop's default injects the whole current_a from the largest
  // pad cluster, and plane_fed downgrades the via findings, so a thin feed
  // between the regulator and its plane can pass unseen. Add "source_ref"
  // (a ref: the regulator, or the part where its feedback senses, to get
  // the drop it does not correct) and "sinks": [{ref, current_a}] to the entry.
  // With both, each strip of the net's pours is judged at the current that
  // crosses it: check_irdrop reports strip_over_current, and check_current
  // uses that in place of its full-current pour_neckdown when the sinks add
  // up to current_a. A negative current_a on a sink feeds current in. A
  // ground net needs that: the connector is its source_ref, each load is a
  // sink, and each regulator's ground pins are a negative sink that takes its
  // output's return back out. current_a is then the sum of the loads.
  // irdrop_mv_max and jmax_a_per_mm are the rail's limits (irdrop_excess,
  // current_density_excess); cell_mm sets the grid (0.015..0.4 mm).
  // check_pdn_z (P8): a rail is judged only with pdn_target_mohm (the
  // target) or transient_a (the load step: target = voltage x ripple_pct,
  // default 5, / transient_a; "voltage", else read from the name, +1V1).
  // sim_blocks holds a switcher's simulated output ripple to a stated
  // ripple_pct; with none stated the ripple gets no verdict.
  // The band ends at the lowest of edge_ns's knee (0.35 / t_r), f_max_mhz
  // and the package corner. package {l_pkg_nh, c_die_nf (both required),
  // r_pkg_mohm, r_die_mohm} replaces the package table's row for the IC;
  // vrm {r_out_mohm, l_out_nh | f_bw_khz} is the regulator's output
  // (default 10 mOhm flat to 50 kHz, flagged as assumed).
  // check_current: a rail of 3 A or more also gets its return net judged
  // (return_net, default GND) unless that net has an entry of its own.

  // check_diffpair (P8), rules_gen gap rules (P5), route_critical (P7).
  // Omit entirely to auto-discover pairs by name suffix (_P/_N, DP/DM,
  // D+/D-); an EXPLICIT empty list disables the check.
  // The router finds a pair by the end of its two names: _P/_N, P/N, DP/DM,
  // +/- or _t/_c. constraints_lint fails any other pair (CANH/CANL,
  // CLK_ACP/CLK_ACM) and gives names that work (pair_name_unroutable)
  "diff_pairs": [{
    "p": "/USB_DP", "n": "/USB_DM", "base": "USB",
    "impedance_ohm": 90,             // differential target
    // (an outer pair is solved over the first plane poured under it: a
    // neighbour plane cut away along the run is skipped. Refill zones first)
    // gap_mm is centre to centre, NOT the edge gap: track width + edge gap
    // (0.3132 + 0.2104 here). Leave it out to use the pair rules_gen solves;
    // a smaller one draws the pair under its diff_pair_gap rule (for names
    // KiCad can't pair, like these, its aiee_diff_clr_* clearance rule), and
    // rules_gen and route_critical name it in `warnings`
    "gap_mm": 0.5236, "max_skew_mm": 5, "max_uncoupled_mm": 5,
    "term_pair_mm": 2.5,             // cross-ref terminal-match window (T2);
                                     // same-footprint P/N pads always match
    // running skew (#476): flagged where it stays over max_phase_skew_mm
    // (default max_skew_mm) for phase_window_mm (else rise_ps / 10 as
    // distance, else 5 mm); route_tune bumps the short leg there
    "max_phase_skew_mm": 0.15, "phase_window_mm": 5, "rise_ps": 500,
    // coupling_factor (3.0): the legs count as coupled where the gap is
    // within this many nominal pitches; max_via_asym (0): how many more
    // vias one leg may have; impedance_tol_pct (10) on impedance_ohm;
    // max_width_imbalance_pct (10): a pair drawn as zones, its two sides
    "coupling_factor": 3.0, "max_via_asym": 0, "impedance_tol_pct": 10,
    // data_rate_mbps is one lane's bit rate, not the port's. check_ratings
    // holds every connector on the pair to it (connector_rate_low, #2153),
    // through the lane's series parts. modulation (nrz | pam4) turns it into
    // a symbol rate, needed when a part is rated in GBd. connectors: the
    // refs the lane goes through, so `datasheet_extract --screen` can judge
    // them at P3, before there is a netlist
    "data_rate_mbps": 480, "modulation": "nrz", "connectors": ["J1"],
    // crosstalk_db (-30): the most one other declared pair may couple into
    // this one at that pair's top frequency; all of them together get 4 dB
    // more (check_si si_pair_crosstalk, #2485). A pair drives when it states
    // data_rate_mbps from 1000 up, t_rise_ns, rise_ps or f_max_ghz
    "crosstalk_db": -30
    // from 10000 up, check_diffpair also holds other nets' pours on the
    // pair's own layer clear of it (diffpair_pour_beside, #2166), by three
    // heights to the nearer plane or by pour_gap_mm. "coplanar": true says
    // the ground beside the pair is meant and its solve had it
  }, {
    // DC Kelvin / low-frequency shunt-sense pair: "kind" sense|kelvin|
    // dc_sense|low_frequency drops the skew, uncoupled-length and impedance
    // limits (kept: open trunk, via asymmetry); optional
    // "max_sense_uncoupled_mm" keeps a routed-together limit. Auto-discovered
    // pairs whose stem ends ISNS/ISENSE/ISEN/CSA/SHUNT/KELVIN get it by name.
    "p": "/ISNS_P", "n": "/ISNS_N", "kind": "sense", "gap_mm": 0.2
  }],

  // route_cleanup --snap-only (P7): nets routed to a matched length. The
  // snap pass leaves every net here (and every diff_pairs member, rf net
  // and high_speed net with impedance_ohm) as routed: re-bending one
  // changes its length.
  "length_match": [{"nets": ["/DQ0", "/DQ1", "/DQS"], "tol_mm": 1.0}],

  // check_detours (P8): a net whose tracks run over twice its shortest
  // route, and 20 mm or more longer, fails verify. A net that is long on
  // purpose (a test coupon, a printed heater, a loop) is named here with the
  // reason and max_mm, the longest track the reason explains (past it the
  // net fails; the lowest holds where entries overlap). net is a name, or a
  // glob with at least two letters or digits of its own. route_improve (P7)
  // leaves these nets as routed. An entry whose nets aren't long is a
  // warning.
  "detours_ok": [{"net": "/monitor/LOOP*", "max_mm": 320,
                  "reason": "break-detect loop round the flex tail"}],

  // check_length_groups (P8) and route_tune (P7): each net's routed length
  // (track + via barrel, pad to pad) held to its group's reference. nets,
  // ref_nets, not_longer_than take fnmatch globs, with or without the
  // sheet's leading "/". No ref_net(s): matched to the group's longest
  // member. ref_stat min|max|mean of the reference nets (default min), or
  // sum: one clock split by a series resistor (CLK_R + CLK), judged only
  // once every part is routed.
  // window_mm [lo, hi] (length - reference) replaces the symmetric tol_mm;
  // max_mm / min_mm / not_longer_than (no net longer than the shortest of
  // these) are absolute bounds. terminals limits the path ends to these
  // refs' pads. Nets here are also left alone by route_cleanup's snap.
  "length_groups": [{
    "name": "BYTE0", "nets": ["DRAM_D[0-7]", "DRAM_DQM0"],
    "ref_nets": ["DRAM_SDQS0_P", "DRAM_SDQS0_N"], "tol_mm": 0.635,
    "not_longer_than": ["DRAM_SDCLK0_*"]
  }, {
    "name": "ADDR_CMD", "nets": ["DRAM_A*", "DRAM_BA*"],
    "ref_nets": ["DRAM_SDCLK0_*"], "window_mm": [-5.08, 0],
    "terminals": ["U1", "U3"], "severity": "error"
  }],

  // place_replicate (P6 place / P7 route, #482): one layout for N
  // identical channels. source = a sheet instance name ("ch1") or path
  // ("/ch1/"), or a ref list; targets = sheet names, or one ref list per
  // target (paired by position). Sheet parts pair by symbol uuid (the
  // netlist's tstamps: the same in every instance of a sheet file), else
  // by ref number mod 100 (R101 <-> R201). transform grid: target i sits
  // at (i+1) * pitch; explicit: offsets, one {dx, dy, rot 0|90|180|270} per target,
  // rotated about origin (default the centre of the source parts). route
  // false = placement only. margin_mm (1.0): slack round the source
  // courtyards' hull inside which shared nets' (GND) copper is copied.
  // place_metrics / route_quality report channel_symmetry.
  "channels": [{"name": "afe", "source": "ch1", "targets": ["ch2", "ch3"],
                "transform": "grid", "pitch": [0, 10]}],

  // check_ddr_timing (P8, #487): the timing budget over the length groups
  // above. groups name length_groups entries: dq = members vs their
  // ref_nets (the DQS pair), addr = members vs ref_nets (CK), dqs = the
  // strobe pair's nets vs the `clock` length group. Parts come from
  // controller_part / dram_part or the refs' MPN/Value field and are
  // looked up in reference/ddr_timing.yaml. Optional: input_levels
  // {data, addr} (AC160 | AC135), slew_vns {dq, dqs, addr, ck} (default
  // 1/2/1/2, the datasheet base point), allowances_ps {isi, xtalk, vref},
  // controller_terms {out_skew_ps, write_calibration, cal_step_tck,
  // write_leveling, leveling_range_tck, max_rate_mts}, timing 1T | 2T.
  "ddr": {
    "controller": "U100", "dram": "U200", "rate_mts": 800,
    "groups": [{"name": "BYTE0", "kind": "dq"},
               {"name": "ADDR_CMD", "kind": "addr"},
               {"name": "DQS0", "kind": "dqs", "clock": "CK"}]
  },

  // check_testpoints (P8, #470): test-point access and coverage. All
  // optional: nets (globs; default every net with 2+ pads), probe_mm 0.5
  // (flying probe), fixture_mm 0.8, pitch_mm 1.27, body_mm 1.0 and
  // body_h_ratio 0.3 (clearance to part bodies: the larger), edge_mm 3.0,
  // max_via_drill_mm 0.5; min_coverage_pct warns under it; fixture true
  // warns on every test point a bed-of-nails pin can't use.
  "testpoints": {"nets": ["+*", "GND", "/NRST"], "min_coverage_pct": 90,
                 "fixture": false},

  // check_pinouts (#1027): an off-board connector with no standard of its
  // own (a harness to a part's leads) held to a "stated" row of
  // reference/connector_pinouts.yaml. Standard headers (JTAG, audio jacks)
  // are found without this. Power entry (#1190): an XT30 is judged on its
  // own; a barrel jack only when its polarity is stated here
  // (barrel-centre-positive | barrel-centre-negative) or in its value; a
  // JST-PH battery lead is listed not_judged (no settled standard).
  // "rated_a" (with "source", the maker's drawing) is what a power connector
  // may carry per contact: an error when power[] asks it for more, and a
  // warning at 2 A or more while it is not stated. "standard" may be left
  // out of an entry that only states a rating. Parts read once, like the
  // HRO DC-005 jack, are jack_part rows in connector_pinouts.yaml instead.
  "pinouts": [{"ref": "J8", "standard": "bedlift-lift-actuator"},
              {"ref": "J2", "rated_a": 15, "source": "maker's drawing"}],

  // check_body_clash (P8, #608): parts whose 3D bodies overlap on purpose (a
  // battery in its holder, a part under a shield). Each needs a why. Anything
  // else that overlaps is an error.
  "mechanical": {"allow_body_overlap": [
    {"refs": ["BT1", "J9"], "why": "the cell sits in its holder"}],
    // up_to_mm caps an allowance for a library model wider than its
    // datasheet body (an overlong ear): a deeper overlap still fails.
    // body_off_board: a part that overhangs the edge on purpose. IR receivers
    // and ESP32 modules are exempt by class already; anything else needs this.
    "allow_off_board": [{"refs": ["U3"], "why": "the sensor lens faces out"}],
    // check_mounting (#1088): a board over 2500 mm^2 (or 80 mm long) with no
    // mounting hole says how it is held instead. by: clip | adhesive |
    // stack | rail | edge_card | castellated | cable | none; why is required.
    "mounting": {"by": "rail", "why": "slides into the case by its side tabs"},
    // check_mounting (#1593): the board against the case it goes in. Write
    // both whenever the brief or a drawing gives the numbers; absent, neither
    // is judged. outline_max_mm [W, H]: the largest the outline may be, tried
    // both ways round; over by more than 0.1 mm: outline_over_cap, warning.
    "outline_max_mm": [50, 40],
    // check_mounting (#1775): parts whose plated holes are on no net on
    // purpose; the others get plated_hole_no_net. why is required.
    "floating_holes": {"refs": ["H3"], "why": "nylon standoff, nothing to tie"},
    // check_mounting: the screw each mounting hole takes. size: M2 | M2.5 |
    // M3 | M3.5 | M4 | M5. Write it whenever the brief names the screw: a
    // hole under ISO 273's fine clearance for it (M3: 3.2 mm) is
    // screw_hole_tight, a warning. Without it the brief's words are read
    // ("four M3 mounting holes"), then the footprint's name and value.
    "screws": [{"size": "M3", "refs": ["H1", "H2"]}],
    // mounting_holes: each hole the case has a boss for, x and y in mm from
    // the outline's bounding box. origin top_left (the default, y down) |
    // bottom_left (y up, as most mechanical drawings) | file (KiCad's own
    // coordinates). No round hole within 0.2 mm of the centre and 0.1 mm of
    // the drill: mounting_pattern_mismatch, error. Extra holes are fine.
    "mounting_holes": {"origin": "top_left", "holes": [
      {"x": 4, "y": 4, "drill_mm": 3.2}, {"x": 46, "y": 36, "drill_mm": 3.2}]},
    // check_model_fit (#1191, #980): a raised part's mounting height as
    // built, against its placed 3D model. datum body_underside (the body's
    // underside above the board top) | lead_protrusion (lead tips past the
    // board bottom); tol_mm default 0.3; source (the drawing or build note)
    // required; model, optional, a file-name substring picking one of the
    // part's models (default the first shown). Off by more than tol_mm:
    // model_mount_height, error. Unlisted parts are not judged.
    "mount_heights": {"U1": {"height_mm": 16.0, "datum": "body_underside",
                             "tol_mm": 0.3, "source": "README: 16 mm printed standoff"}},
    // check_body_clash (#1187): how high a plug-in module or daughterboard
    // stands, its underside above the board, in mm. Modules found on
    // PinSocket_*_P2.54mm_Vertical strips are lifted without this (socket
    // height + its own pin header's base, reference/socket_heights.yaml).
    // A Module:/dev-board footprint on no socket and no entry here is listed
    // in standoff_unstated and judged as drawn. height_mm 0: soldered flat.
    "module_standoff": [{"refs": ["U1"], "height_mm": 11.0,
                         "why": "Pico on 8.5 mm female headers"}],
    // check_body_clash (#2105): a board held off another on spacers, plugged
    // in through a connector pair. mated_height_mm: board face to board face
    // with the pair seated, source: where that came from (datasheet page or
    // measured). Spacers shorter: stack_height_mismatch, error; longer by more
    // than lift_mm (default 0.5): warning. body_mm, optional: the plastic of
    // ref alone, compared with its 3D model (stack_height_model, 0.2 mm).
    "board_stack": [{"ref": "J1", "mate": "main board J5",
                     "mated_height_mm": 11.0, "spacer_mm": 11.0,
                     "source": "datasheet p.1", "body_mm": 2.5}],
    // check_body_clash (#1622): the room an enclosure, a shim or a heatsink
    // leaves. side top | bottom; max_mm outward from that side's board face;
    // why required. Every 3D body is held to both sides' limits, so a
    // top-side part's pin tails count against the bottom one. rect
    // [x1, y1, x2, y2] in board mm, optional: its own limit, in place of the
    // whole side's inside it (a lower shim, or a pocket in the lid with a
    // larger max_mm). Lowest wins where rects overlap. Past it:
    // body_over_height, error. Absent: no height is judged.
    "height_limits": [
      {"side": "top", "max_mm": 12.0, "why": "lid inside face, case.step"},
      {"side": "bottom", "max_mm": 2.5, "rect": [10, 10, 40, 30],
       "why": "2.5 mm shim under the board"}]},

  // netlist_audit rules 34-35 (#1137): design intent no design file holds.
  // modules: a part drawn with another part's symbol, by what it really is
  // (an mcu_pins.yaml row's Value), so its pin functions are looked up
  // right. bus_unread: a named-bus member (Z80 MREQ/IORQ/RD/WR, JTAG, a
  // data byte) the board's master leaves unread on purpose. swaps (rule
  // 8b, #843): a part whose CC1/CC2 or left/right channel is crossed on
  // purpose; pair (cc or lr) narrows it, and the swap is then not listed
  // as info. why is required.
  "design_intent": {
    "modules": [{"ref": "U1", "is": "Arduino Nano RP2040 Connect",
                 "why": "README: the board takes a Nano RP2040 Connect"}],
    "bus_unread": [{"net": "ZXIORQ", "why": "the board only watches memory cycles"}],
    "swaps": [{"ref": "U7", "pair": "lr",
               "why": "README: R channel drives the left speaker"}]},

  // check_surge (P8, #492): IEC 61000-4-5 surge / 61000-4-4 EFT on cable
  // ports. Only declared ports are judged. kind picks the assumed level from
  // reference/surge_levels.yaml (environment residential | industrial, by
  // cable_m and outdoor); level_kv / eft_kv force one. no_surge: "why"
  // says the port gets no surge test (its own AC adapter, a USB cable); the
  // burst still counts. sim_blocks reads the same ports, and reports a supply
  // clamp's surge as not judged when its connector states neither.
  // earthed adds the line-earth modes on dc_power and mains. nets (globs)
  // narrows the lines (a USB-C port: VBUS). clamps overrides a clamp's ratings {vbr, vc, ipp_a
  // (8/20), ppk_w, vrwm}; abs_max a pin's limit (ref or ref.pin).
  // The clamp is modelled as a straight line from vbr at 0 A to vc at ipp_a.
  // A part whose datasheet breakdown (at 1 mA) sits far below its clamp at
  // 1 A (an ESD array: 13.3 V breakdown, 19 V at 1 A) is then judged too
  // low at small currents: give vbr from the 1 A row.
  // nets are matched against the connector's own pad nets only. A glob that
  // names a net past a series resistor or filter matches no line, and the
  // port is judged on nothing with no warning (nothing_to_judge is set only
  // when no port is declared). Leave nets out for the kind's default, and
  // check the report lists lines for every port.
  // The other polarity (#577): abs_min a pin's lower limit (ref or ref.pin,
  // e.g. -0.3). A clamp's bidirectional (true/false) and forward drop vf_v
  // at vf_a (A) decide what the negative pulse sees: -Vc for a bidirectional
  // clamp, -Vf for a unidirectional one; a vf_v implies unidirectional.
  // series rates a series part for one 8/20 pulse: pulse_w (W, a resistor,
  // over its chip size's thick-film rating in reference/resistor_pulse.yaml),
  // i2t_a2s (a fuse or PPTC: over it the part opens, a warning), ipk_a (any
  // part's peak current).
  // regen (#1634): a motor that brakes pushes its energy into the bus
  // capacitors, V = sqrt(v_bus^2 + 2 E / C). One entry per bus: net, v_bus
  // (the highest supply voltage), and energy_j (what comes back in one stop)
  // or inertia_kgm2 (rotor plus load, at the shaft) with max_rpm and returned
  // (the share that comes back, 0..1, default 1). extra_cap_uf adds capacitors
  // wired to the bus off this board. held_v is the voltage a brake chopper
  // holds the bus to, or a battery that takes the current back; leave it out
  // when a diode, an ideal-diode switch or a mains supply is in the way.
  // abs_max (ref) also sets a FET's or a module's limit here.
  "surge": {"environment": "residential",
            "ports": {"J1": {"kind": "dc_power", "cable_m": 2, "nets": ["VBUS"],
                             "level_kv": 0.5}},
            "clamps": {"D1": {"bidirectional": false, "vf_v": 3.5, "vf_a": 50}},
            "abs_max": {"U2.3": 30}, "abs_min": {"U2.3": -0.3},
            "series": {"R4": {"pulse_w": 150}, "F1": {"i2t_a2s": 0.02},
                       "L2": {"ipk_a": 30}},
            "regen": [{"net": "+24V", "v_bus": 26.4, "inertia_kgm2": 2e-5,
                       "max_rpm": 3000, "returned": 0.8,
                       "extra_cap_uf": 1000, "held_v": 30}]},

  // check_fw (#1643): the external clocks a microcontroller runs from. clock is
  // hse (the high-speed one) or lse (32.768 kHz). mode is crystal (the default:
  // the part drives a crystal or resonator), bypass (a clock is fed in) or
  // internal (the firmware does not use the external one). It overrides what
  // the firmware folder says for that part and clock; without either, no clock
  // is judged. A clock whose pin reaches no source is clock_source_absent.
  "mcu_clocks": [{"ref": "U1", "clock": "hse", "mode": "bypass",
                  "note": "the PHY's 25 MHz output"},
                 {"ref": "U1", "clock": "lse", "mode": "internal"}],

  // check_isolation (P8, #353): isolation domains and barriers against IEC
  // 60664-1 / 62368-1 (reference/iso_tables.yaml, every row marked read or
  // not). Not judged without this block. Every barrier value is required: a
  // missing one is exit 2, none is assumed. impulse_v may be mains_v_rms +
  // overvoltage_category. standard iec60664-1 | iec62368-1; grade functional
  // | basic | supplementary | reinforced; material_group I | II | IIIa | IIIb.
  // Optional: withstand_v_rms / peak_v (Table F.7a), min_clearance_mm /
  // min_creepage_mm (the board's own floor over the tables), inner_min_mm (same
  // inner layer, as solid insulation), solid_min_mm (through the laminate),
  // column general | printed_wiring, grade_why (a functional barrier over 50 V
  // rms, 60 V DC or 70.7 V peak is an error without one: say in three words or
  // more why no one needs protecting). parts: the ONLY parts allowed pins in
  // both domains, each with the ratings that must cover the barrier. floating:
  // nets known to be in no domain (globs); their copper still counts as
  // shortening the path. Mask earns no credit.
  // rules_gen (P5, #595) writes aiee_iso_<barrier>_outer/_inner from this block
  // and route_auto hands the pair to Freerouting. Outer is the creepage number
  // as a straight distance; slot_earns_creepage: true on a barrier drops it to
  // the clearance number and leaves the path round the slot to check_isolation.
  // A part in parts whose rating covers the barrier gets a pad-to-pad exception.
  // Net globs take * and ? only (no [..]); KiCad matches them case-insensitively.
  // check_return_path asks for no ground under a transformer whose pads sit on
  // both sides of a barrier (power_loop_no_plane).
  "isolation": {
    "domains": {"HOST": {"nets": ["VBUS", "GND_USB", "/usb/*"]},
                "LOGIC": {"nets": ["+3V3", "GND", "/mcu/*"]}},
    "barriers": [{"name": "usb", "between": ["HOST", "LOGIC"],
                  "standard": "iec60664-1", "grade": "basic",
                  "working_v_rms": 250, "impulse_v": 4000,
                  "withstand_v_rms": 5000, "pollution_degree": 2,
                  "material_group": "IIIa", "altitude_m": 2000}],
    "parts": {"U1": {"kind": "digital_isolator", "grade": "basic",
                     "working_v_rms": 400, "impulse_v": 8000,
                     "withstand_v_rms": 5000, "creepage_mm": 8.0,
                     "source": "datasheet, rev"}},
    "floating": []},

  // check_creepage (P8) + rules_gen (P5, T6): IPC-2221 spacing for pairs
  // > 30 V apart. rules_gen emits named aiee_hv_* clearance DRU rules from
  // these (never hand-author HV rules); check_creepage audits the routed
  // copper. T2: reports EVERY violating item pair (not just the worst per
  // net pair); violation pos = the actual gap midpoint. check_ratings reads
  // these as each rail's worst case, ahead of the power tree and net names.
  // min (optional): the lowest the rail runs at (a USB-PD VBUS at its
  // lowest allowed contract, a battery at cut-off); sim_board re-runs its
  // DC scenarios there and judges MOSFET on-state drive (mosfet_underdrive).
  // check_ratings holds a gate driver's undervoltage lockout against it
  // (driver_uvlo_margin, #1629), else against a rail_budget source's
  // vout_min_v, else against `voltage`.
  // clamp_v (optional): what a surge can drive the rail to, the clamping
  // voltage of what holds it (a TVS's VC at its pulse current); breakdown_v
  // (optional): the highest it sits at with no clamp current (the TVS's
  // V(BR) max). check_ratings judges every part on the rail against them
  // (rating_over_clamp), ahead of any TVS it finds on the rail (#500).
  // max (optional): a positive rail's worst case, where it is above
  // `voltage` (a 48 V bus that charges to 54 V); constraints_lint warns
  // when it is under `voltage`. Only netlist_audit's rating rules
  // read it (rule 39, a supply pin against its datasheet rating; rule 19,
  // a driver's high into a receiver), so the sims, check_converter and
  // check_ratings still run the rail at `voltage` (#1761). Rule 39 judges
  // each IC supply pin on the rail at `max`, else `voltage`; a rail with
  // no entry is judged at its name's volts (+5V), and a USB supply net
  // with none (VBUS, VBUS_*, VUSB, a connector's VBUS pin) at 5.5 V, the
  // most a default 5 V USB 2.0/3.x VBUS reaches at the connector: state
  // VBUS if the board keeps it lower (an overvoltage switch) or higher
  // (USB PD). Each warns (abs_max_margin) when the pin's absolute
  // maximum is less than 5 % of the rail above it (#1748).
  // `min` is also the low end netlist_audit judges a linear regulator's
  // input at (ldo_dropout): state it for a battery rail (#2236).
  // check_ratings holds each supply pin's recommended minimum to `min` too
  // (rating_outside_recommended, scenario "supply at its lowest"): state it
  // for an input with a range, 15 to 20 V, where `voltage` says 20.
  // check_converter judges a boost at its input's `min` as well as at
  // `voltage` (peak current, Isat, the load its switch limit allows), since
  // a boost works hardest at its lowest input: state it for a battery rail.
  "voltages": [{"net": "HV_BUS", "voltage": 48, "max": 54},
               {"net": "VBUS", "voltage": 21, "min": 9,
                "breakdown_v": 26.9, "clamp_v": 35.5}],
  // pin_modes (sim_board): how its io scenarios treat an IC pin, by refdes
  // and pin number or function name. io/output/gpio: driven low and high;
  // od: an open-drain status line; analog/adc/input/nc: never driven (an
  // ADC input on a peak detector, an unused pad). Without it, pins with a
  // GPIO name (PB11, IO5) or an SoC pad function (ENET2_TX_EN,
  // UART4_TX_DATA) are driven, unless the net is named as analog (ADC_x,
  // x_SNS, x_DIV, x_MON). `--pin-mode U1.PB11=analog` does the same. An
  // SDA/SCL pin marked input or nc is a strap sharing the name (a USB
  // hub's CFG_SEL0/SCL), not an I2C line: no pull-up finding for it.
  // netlist_audit (mcu_pin_function) takes an STM32 pin marked io, output,
  // gpio or od as plain I/O (a bus driven by firmware), so its net's name
  // asks for no alternate function (#2236).
  "pin_modes": {"U1": {"PB11": "analog", "PC3": "analog"},
                "U100": {"B15": "output"}},
  // io_supply (sim_board): the pin whose rail an IC's driven I/O swings to,
  // by refdes and pin number or function name, where that is not the IC's
  // highest supply: a USB-PD sink fed from VBUS whose GPIOs run from its
  // own 3.3 V VDDD. The pin must be on a rail (declare it in `voltages`).
  // Wins over the part's row in reference/io_supply.yaml; without either,
  // io_high drives the IC's I/O at its highest supply.
  // `--io-supply U101=VDDD` does the same.
  "io_supply": {"U101": "VDDD"},
  // interface_levels (check_ratings, #1006): the signal level an
  // off-board connector's pins carry, where the net has no stated
  // voltage. Each listed pin (all its pins without `pins`) drives its
  // net between min (default 0) and max, so a part on the net rated
  // below the level is flagged. USB D+/D- (3.6 V) and CC (5.5 V) pins on
  // a USB connector are bounded without an entry.
  // sim_board also takes min and max as the signal at an op-amp input
  // (opamp_headroom) or an analog switch pin (analog_switch_outside_rails)
  // the connector reaches (#1642).
  "interface_levels": [{"ref": "J3", "max": 5.0, "pins": ["2", "3"],
                        "why": "RS-232 receiver side clamps to 5 V"}],
  // line_inputs (netlist_audit line_input_headroom, #1572): an off-board
  // line input and the HIGHEST level its source sends (its full-scale
  // output, not its nominal), as vrms, dbv (dB re 1 Vrms) or dbu (dB re
  // 0.7746 Vrms). Each listed pin (every pin not on ground without
  // `pins`) is followed through resistors, capacitors and beads to an
  // ADC input in reference/adc_inputs.yaml; above its full scale it warns
  // and suggests a divider. Consumer line out is -10 dBV, pro +4 dBu, a
  // CD player or DJ controller 2 Vrms.
  // sim_board swings the same level about its bias at the op-amps and
  // analog switches it reaches (#1642).
  "line_inputs": [{"ref": "J4", "vrms": 2.0,
                   "why": "line in from a DJ controller"}],
  // analog (netlist_audit, #1639): an analog net and what its signal does.
  // band_hz is the highest frequency in the signal: rc_corner_vs_band warns
  // when the RC filter before the pin reading it has its corner under 3x
  // that. temp_min_c and temp_max_c are what a thermistor on the net has to
  // read (default 0 to 85), for adc_divider_range.
  "analog": [{"net": "/ISENSE", "band_hz": 10000,
              "why": "current sense for a 2 kHz control loop"},
             {"net": "/T_FET", "temp_min_c": -20, "temp_max_c": 120}],
  // input_drive (sim_board resistor_overpower, #1618): what an off-board
  // connector's signal pins are driven with, where the sims leave the
  // connector open: v_high and v_low (default 0) in volts and duty, the
  // share of time at v_high (default 1, a DC level). Each listed pin
  // (every pin not on ground without `pins`) puts that drive on each
  // resistor on its net, P = Vrms^2/R with the resistor's far end at its
  // rail's volts or 0 V (a clamp, an opto LED, a base), against its P70
  // derated to ambient_c: error over it, warning above half.
  // v_low and v_high are also the signal sim_board holds op-amps and
  // analog switches to (#1642).
  "input_drive": [{"ref": "J5", "pins": ["1"], "v_high": 24, "duty": 1.0,
                   "why": "PLC digital input, 24 V field side"}],
  // voltage_pairs (T2): explicit net-PAIR differential that node voltages
  // cannot express (bridge/AC inputs - two 57 V taps carry 114 V between
  // them). Overrides the derived difference for that pair; a pair declared
  // <= 30 V WAIVES the derived check (recorded in the report). A pair
  // below the larger declared `voltages` figure of its own two nets warns
  // (creepage_pair_understated) unless it carries "why": the override
  // would otherwise relax spacing with no reason on record (#651).
  "voltage_pairs": [{"a": "/poe/POE_TAP_A1", "b": "/poe/POE_TAP_A2",
                     "voltage": 114}],
  // coating (T2) selects the IPC-2221 Table 6-1 row per item type:
  // none -> B2 traces/vias, A6 exposed lands; soldermask -> B4 masked
  // traces/tented vias, A6 lands (mask relief exposes them); conformal ->
  // A5/A7. Inner layers are always B1. CLI --coating overrides.
  "coating": "soldermask",
  // package_ratings: a part rated for its nets at its own pin pitch (a
  // 48 V controller's 0.5 mm pins, a 100 V 0402). rules_gen emits one
  // clearance rule scoped to that courtyard after the HV rules;
  // check_creepage keeps the pairs as dru_footprint_scope warnings.
  // Zones are never covered: a pour under the part keeps the net-wide rule.
  // layer (optional, "F.Cu" or "B.Cu"): the part's own side. The courtyard
  // term is layer-blind, so without it the rule also lowers the other outer
  // layer under the part, below the fab's outer floor (dfm_release flags it).
  // pads_only: just the part's own pads (fanout tracks keep the net-wide
  // rule too).
  // rules_gen names each part whose own pads break an HV rule and that has no
  // entry here, or one its pads can't meet (hv_unmeetable_at_pads).
  "package_ratings": [{"ref": "U2", "clearance_mm": 0.1, "layer": "F.Cu",
                       "why": "LM5069 VIN pin, 0.5 mm pitch"}],

  // check_si (P8): signal integrity of the nets that need it. Nets are
  // found by name and driver (clocks, RMII, I2S, SPI, USB, Ethernet MDI,
  // crystals); this block only declares a net the names miss, corrects a
  // class or edge, or sets a target. Every key is optional. A USB pair is
  // full speed by name (USB_DP, USB_UP_DP, USB_DP_C): give a high-speed one
  // class usb_hs. Two nets named like a fast pair (J1_DP / J1_DN) that get
  // no class are listed in not_judged until they have one, or are ignored.
  // via_backdrill + check_via_stubs (#478): opt-in controlled-depth drilling.
  // Off JLC only. depth_tol_mm: from the fab's quote (default 0.15).
  "backdrill": [{"net": "/SIG", "drill_mm": 0.5, "depth_tol_mm": 0.1,
                 "max_stub_mm": 0.4, "vendor": "pcbway"}],
  "si": {"nets": {"/ETH_CLK": {"class": "osc_clock", "t_rise_ns": 1.0,
                               "z0_ohm": 50, "z0_tol_pct": 20,
                               // swing_v: default 3.3; a usb_hs net without
                               // it is judged at 0.4 V with its fast edge and
                               // at 3.3 V with full speed's 4 ns, the worse kept
                               "driver_ohm": 20, "swing_v": 3.3,
                               // sim_si, for the simulated crosstalk: which end
                               // drives ("U1" or "U1.3"), the receiver's load,
                               // its noise margin (default 12% of its swing)
                               "driver": "U1", "c_in_pf": 3, "r_in_ohm": 1e6,
                               "noise_margin_v": 0.4,
                               // aggressor false: no crosstalk is worked out
                               // from this net; victim analog|digital|ignore
                               // (as "victims"). zdiff: a pair half's target
                               // (its class's: USB 90, eth_mdi 100);
                               // zdiff_ohm overrides it, zdiff_tol_pct (15)
                               "aggressor": true, "victim": "digital"}},
         "ignore": ["/SLOW_CLK"],
         "victims": {"/VREF": "analog"},
         "groups": [{"name": "rmii_tx", "ui_ns": 20,
                     "nets": ["/RMII_TXD0", "/RMII_TXD1", "/RMII_TX_EN"]}],
         "xtalk_sim_top": 3,     // worst crosstalk estimates simulated; 0 = none
         // peak audio volts at a class-D amplifier's inputs (#1632). Left
         // out, it is the supply over the part's strapped gain, else 1.41
         "classd_input_v": 1.4},

  // check_antenna (P8): which modules have a PCB antenna, for a part
  // reference/rf_modules.yaml does not know or names wrongly. "pcb" checks
  // the copper under its antenna end and its place at the board edge;
  // "external" (u.FL / IPEX) skips it.
  "antennas": {"U7": "pcb"},

  // check_transformer (P8, #644): a transformer's topology (flyback |
  // forward, default its row's in reference/transformers.yaml) and the turns
  // each winding in use should have, keyed by its two outer pins ("8-13":
  // the 12 V winding from 8 to 13 through the drawing's 10-11 bridge).
  "transformers": {"T1": {"topology": "flyback",
                          "turns": {"8-13": 7, "5-4": 11}}},

  // check_antenna (P8, #371): a board's own antenna copper (IFA, meander,
  // patch, chip antenna). No footprint says where it is, so the row does.
  // nets, refs or poly name the copper (a poly takes what it touches).
  // keepout (poly) or keepout_mm (around the copper's box): no other copper
  // on any layer, ground included. With a feed and a short side by side the
  // box stops short_contact_mm (1.5) before their line, since the arms land on
  // the ground; over_ground: true (a patch) exempts the ground nets.
  // feed and short [x, y] must be on the copper; the short must reach
  // ground_nets within short_reach_mm. ground_edge: farthest copper to ground.
  // edge_max_mm: to the board edge. reference: a name in
  // reference/pcb_antennas.yaml or {source, polys, anchor, ground_mm}; rot
  // degrees about the anchor, the anchor put on feed, compared by area
  // (geometry_tol_pct, else the reference's area_tol_pct, else 5 %).
  // sim: `sim_solve antenna --out`'s result.json, judged
  // against band_hz and min_efficiency.
  "pcb_antennas": [{"name": "A4", "refs": ["AE1"], "ground_nets": ["GND_A4"],
                    "keepout_mm": 2.0, "feed": [12.0, 3.0], "short": [10.2, 3.0],
                    "ground_edge": {"height_mm": 5.6, "tol_mm": 0.3},
                    "edge_max_mm": 1.0, "reference": "ti-an043", "rot": 0,
                    "band_hz": [2.4e9, 2.5e9], "min_efficiency": 0.5,
                    "sim": "reports/antenna_a4/result.json"}],

  // check_rf_match (P8, #488): a matching network's populated values vs
  // the load it feeds. load (a ref; or net, the feed) and zin "R+jX@f"
  // (datasheet / measured) or s1p (Touchstone one-port, relative to this
  // file); band_hz [lo, hi] (default: the zin frequency); z0 50, rl_db 10,
  // model "generic0402" | "ideal". Design a network: pcb-flow rf_synth match.
  // A power stage (#1598): z_target, the impedance the network must present
  // at z_net (default: where the walk ends), within z_tol_ohm; RL is then
  // judged only when z0 or rl_db is given. c_shunt: the switch node's Coss +
  // capacitors + copper over ground, inside band_pf; coss_pf is the
  // charge-equivalent Coss(tr) per FET (or {ref: pF}), read from the
  // extraction when absent. Mark empty sites DNP on the board itself.
  "rf_match": [{"load": "AE1", "zin": "22-j31@2.45G",
                "band_hz": [2.4e9, 2.4835e9], "rl_db": 10},
               {"load": "J301", "zin": "50", "z_target": "4.13+j0@20M",
                "z_tol_ohm": 0.4, "z_net": "/TANK_B",
                "c_shunt": {"net": "/SW", "fets": ["Q201", "Q202"],
                            "coss_pf": 158, "band_pf": [403, 449],
                            "basis": "Coss(tr) from the model sweep"}}],

  // check_cap_load (P8): the cable capacitance in pF an op-amp sees through
  // each connector, for its phase margin. A connector not named gets 1000 pF
  // (10 m of audio cable at ~100 pF/m); a board-to-board header is ~20.
  "cable_pf": {"J3": 1000, "J7": 20},

  // check_ldo_esr (#356): the output capacitors of an ESR-compensated LDO
  // (reference/ldo_output_cap.yaml) by ref, where the footprint and value
  // don't say the dielectric or the ESR. A string is the dielectric
  // ("tantalum", "ceramic", "electrolytic", "polymer"); an object gives
  // dielectric and/or esr_ohm (a series resistor's or the datasheet's ESR).
  // Where the window has a floor (LM1117 0.3 ohm), only esr_min_ohm with
  // esr_source (the capacitor datasheet's minimum ESR and where it is) or a
  // series resistor shows it; else ldo_esr_floor_unproven (#1589).
  // sim_blocks reads the dielectric and esr_ohm too, for any regulator's
  // output capacitors: without an ESR for a tantalum, electrolytic or
  // polymer it reports the load step and phase margin and judges neither.
  "ldo_caps": {"C5": {"dielectric": "tantalum", "esr_min_ohm": 0.5,
                      "esr_source": "T520 datasheet p. 2"},
               "C7": {"dielectric": "ceramic", "esr_ohm": 0.5}},

  // netlist_audit switched_load_droop (#1093): a capacitive load a bridge
  // or switch steps (a PDLC film, a piezo, an LCD segment), in farads. nets
  // [a, b] for a load across two bridge legs, net for one leg to ground; the
  // step charge is judged against its converter's current limit and output
  // capacitance (reference/source_limits.yaml converters).
  "switched_loads": [{"nets": ["/PANEL_A", "/PANEL_B"], "capacitance_f": 1.4e-7}],
  // check_rail_budget (P8, #1118): a load's supply pin against its minimum
  // after the source's low limit, each net's copper drop and each series
  // part's DCR x current. All by refdes, each merged over its row of
  // reference/rail_budget.yaml. sources: pins (output pin function or pad
  // number regex), vout_v (the nominal, else read from the net name),
  // vout_min_v (the low limit itself), sense (the refdes of the part that
  // takes the feedback off the rail, a sense resistor or the divider's top
  // one: the source holds that point, so a load only loses the copper beyond
  // it). series: dcr_max_ohm, the datasheet's
  // max DC resistance (a bead's value string is never read as DCR); beads
  // FB* and inductors L* are followed without an entry, and are a warning
  // until they have one. loads: pins, vmin_v, current_a (else
  // source_limits.yaml's i_supply), reset_max_v (the highest its brown-out,
  // reset or undervoltage threshold can sit, for the level the firmware or
  // part number picks; reset_threshold_in_range, #1628). A part on several
  // rails (an FPGA) gives these by net instead: {"U7": {"rails": {"0V85":
  // {"vmin_v": 0.825, "current_a": 12}, "1V8": {"vmin_v": 1.746}}}}; only
  // the nets listed are judged, each over what the entry says beside rails.
  "rail_budget": {"sources": {"U2": {"pins": "VOUT", "vout_v": 1.8,
                                     "vout_min_v": 1.782}},
                  "series": {"FB2": {"dcr_max_ohm": 0.25}},
                  "loads": {"U5": {"pins": "VDDA", "vmin_v": 1.71,
                                   "current_a": 0.13}}},

  // netlist_audit pair_polarity_swap / pair_split / pair_lane_order
  // (#1217): a connector's pinout where its symbol's pins are bare numbers
  // (a generic header, a magjack drawn as Conn_01x12). Each pin's name is
  // read like a symbol's: USB D+/D-, TD+/RD-, BI_DA+, LVDS RXIN0+/CLK-,
  // HDMI/DSI D0P/CLKN, E1 TTIP/RRING. A connector neither this nor its
  // symbol names is reported not_judged, never guessed.
  "connector_pinouts": [{"ref": "J4", "pins": {"1": "TD+", "2": "TD-",
                         "3": "RD+", "6": "RD-"},
                         "source": "HR911105A datasheet pin table"}],

  // check_thermal (P8), place_anneal spreading term (P6)
  "thermal": [{"ref": "U2", "power_w": 0.8, "net": "GND", "dt_c": 40,
               "min_vias": 4, "min_vias_in_pad": 4},
              {"ref": "L1", "power_w": 1.1, "net": "VL", "dt_c": 40,
               "airflow_m_s": 1.0,
               "rating": {"rise_c": 40, "current_a": 24.5, "dcr_ohm": 0.0028,
                          "source": "XAL1010-222 datasheet: Irms, 40 C rise"}},
              {"ref": "U3", "power_w": 3.0, "net": "GND", "dt_c": 70,
               "theta_ja_c_w": 29,
               "theta_source": "LMG2100R044 SNOSDF9B 5.4 Thermal Information"}],
  //        min_vias: the datasheet's thermal-via floor (a count >= 0) for
  //        the vias of net near the part; fewer is an error on any part,
  //        whatever its copper says, and 0 asks none (a warning where an
  //        array is needed, until verify-waivers.json waives it for the
  //        part). An error when net has no pour, planes entry or pad on
  //        another layer. min_vias_in_pad: how many must have their centre
  //        inside the exposed pad itself. Without min_vias, an
  //        array (one via per 1.1 mm square of the pad hull, 4 to 36) is
  //        asked as a warning only when the copper alone can't meet dt_c.
  //        On 4+ layers a copper-model part is credited with the net's
  //        inner planes from 4 vias (or its min_vias, if lower, but at
  //        least 1); short of that, a rise within dt_c with the planes but
  //        over it on the part's own-side copper is listed in not_judged.
  //        airflow_lfm | airflow_m_s (never both): forced air over the part.
  //        Declare it only when the board has the fan (a requirement, not
  //        a hope); theta is cut by TI SCBA017D's least QFN improvement
  //        (x0.876 at 150, x0.817 at 250, x0.771 at >= 500 LFM). Absent =
  //        still air. rating: the part's own datasheet self-heating rating
  //        (rise_c at current_a through dcr_ohm; source required) replaces
  //        the copper-area model - for inductors and other parts the
  //        datasheet rates by temperature rise. power_w stays the TOTAL
  //        loss (copper + core). theta_ja_c_w (+ theta_source, required):
  //        the datasheet's JEDEC 2s2p theta_JA, used as-is in place of the
  //        copper model (no area or via credit on top; optimistic on a
  //        crowded board). A part takes rating or theta_ja_c_w, not both;
  //        airflow multiplies either. theta_ja_c_w is the NO-heatsink
  //        figure: under 90 % of a known part's, under 10 C/W, or a
  //        theta_source that speaks of a heatsink, with no heatsink
  //        declared, is an error. theta_jb_c_w: junction to board, which
  //        place_judge.py adds to the board's heat (5 C/W when absent).
  //        slug: "top" | "bottom" - a pad-up package (exposed pad on top,
  //        for a heatsink). Known pad-up parts (TPA3221 by Value or LCSC
  //        C475500, TPA3116D2, TPA3255, a TI TPA/TAS MPN ending DDV/DAD/
  //        DKD/DKQ) need no slug key; their board path is the no-heatsink
  //        theta_JA, no via array is asked of them, and a pad-up part with
  //        no thermal entry is a warning.
  //        heatsink: {"theta_sa_c_w": 20, "source": "...", "part": "...",
  //        "hold": "clip|screw|pushpin|adhesive|lid", "mount_refs": "H5,H6",
  //        "theta_jc_c_w": 1.1, "interface_c_w": 1.1 | "interface_mm": 0.1
  //        + "interface_k_w_mk": 3 [+ "contact_mm2": 29],
  //        "spreading_c_w": 1, "ref": "HS1", "side": "top|bottom",
  //        "rect": [x1, y1, x2, y2]} - in parallel with the board
  //        path; theta_jc and contact_mm2 default to a known pad-up part's
  //        RthetaJC(top) and slug area; clip/screw/pushpin need mount_refs
  //        on the board. side + rect (both or neither; board mm): where it
  //        sits. Away from the part, copper and mask opening must each
  //        cover 90 % of rect; held by clip/screw/pushpin, two or more
  //        mount_refs holes on it, with the part between them.
  //        tj_max_c: absolute junction limit, against the box air
  //        (enclosure) or ambient_c. power_max_w: continuous worst case;
  //        over budget without "governor" (the firmware limit) warns.
  //        near_ok: {"TH1": "reads U8's case"} - a heat-sensitive part
  //        (crystal, NTC, reference, battery, electrolytic) meant to sit
  //        within 10 mm of this one, with the reason; others warn.
  //        rated: {"output_w": 100, "efficiency": 0.9 | "loss_w": 11,
  //        "source": "..."} - what the part loses at the product's
  //        continuous rated output. More than power_w and power_max_w
  //        with no governor is an error; an efficiency is scaled up to the
  //        rated output requirements.md section 3 states.

  // check_thermal (P8): a hard-switched FET's operating point; refs are the
  // FETs that share it. Its loss (hot Rds_on, V-I overlap, gate charge, dead
  // time diode) x theta + air past tj_max is an error. duty: the share of
  // the period it conducts (default 1, the worst case). The part's figures
  // (rds_on_mohm: 25 C maximum; qg_nc, tr_ns, tf_ns, vf_v, theta_ja_c_w,
  // tj_max_c) come from its reference/fet_power.yaml row unless given here
  // with a source. A figure nobody gives is named in not_judged. theta is
  // the FET's own thermal entry when it has one.
  "fet_switching": [{"refs": ["Q1", "Q2"], "vds_v": 24, "current_a": 6,
                     "fsw_khz": 400, "vg_v": 10, "dead_ns": 30, "duty": 0.5,
                     "rds_on_mohm": 8, "qg_nc": 20, "tr_ns": 6, "tf_ns": 5,
                     "vf_v": 0.9, "theta_ja_c_w": 50, "tj_max_c": 150,
                     "source": "the FET datasheet's tables 4 to 7"}],

  // check_thermal (P8): the box the board sits in. Air = room_c (30) +
  // heat / (walls + stack-effect vents); heat = the thermal entries'
  // power_w + other_w. box_mm or "stl" (assembled box, bounding box).
  // Vent areas in series: inlet low, riser (edge gap past the board),
  // outlet high. material sets Tg (PLA PETG PCTG ABS ASA PC) or tg_c.
  // floor: feet (default, half the floor convects) | flat | open.
  // k_w_mk: the walls' conductivity in W/mK (default 0.2, printed plastic).
  "enclosure": {"box_mm": [106, 96, 46.8], "wall_mm": 2.4,
                "material": "PETG", "room_c": 30, "other_w": 1.4,
                "inlet_mm2": 3300, "riser_mm2": 228, "outlet_mm2": 3300,
                "stack_mm": 40, "floor": "feet"},
  // the air when there is no enclosure (C); tj_max_c and ripple life use it,
  // and check_ratings holds every part's operating range, resistor power
  // (derated from 70 C to 0 at 155 C, also in sim_board), fuse rerating
  // and PPTC hold current against it (a PPTC also at this plus the heat of
  // the `thermal` parts and of the diode in series with it). With an
  // enclosure and no ambient_c, check_ratings takes the box air
  // check_thermal works out; with neither, 25 C, said so in its report's
  // `ambient`.
  "ambient_c": 45,
  // check_ratings: the coldest the board starts in (C); a part whose
  // operating range starts above it is an error. Absent: not checked.
  "ambient_min_c": -20,

  // check_thermal (P8): bulk-capacitor ripple current and life
  "ripple": [{"ref": "C5", "irms_a": 0.55, "rated_irms_a": 0.6,
              "freq_multiplier": 1.2, "source": "Rubycon PX ripple table",
              "irms_max_a": 1.25, "life_h": 2000, "rated_c": 105,
              "life_min_h": 30000, "chem": "electrolytic"}],
  //        irms_a over rated_irms_a x freq_multiplier: > 100 % error,
  //        > 75 % warning; irms_max_a over the rating warns; life_h at
  //        rated_c scaled 2x per 10 K (polymer 10x per 20 K) to the air +
  //        5 K x share^2, under life_min_h warns.

  // placelib/place_seed/place_metrics/place_anneal (P6)
  "placement": {
    "judge": {"signal_layers": ["F.Cu", "B.Cu"], "via_mm": 0.45,
              "loss": {"db_per_mm": 0.068, "max_db": 7.3, "fixed_db": 1.5,
                       "min_rate_mbps": 20000, "source": "...",
                       "swap_groups": [["TX1", "TX2"]]},
              "ambient_c": 45, "h_w_m2k": 20, "airflow_lfm": 400,
              "airflow_source": "...", "heat_source": "..."},
    //        what place_judge.py scores against; each is asked for by name
    //        when it is needed and missing. loss.max_db is the whole budget
    //        and fixed_db what connectors and vias take of it. swap_groups:
    //        lanes the design is free to trade. h_w_m2k counts both faces.
    //        airflow_lfm scales a heatsink whose figure states `ref_lfm`
    "pad_margin_mm": 0.0,
    //        how far pad fields grow for the place gate's overlap test
    //        (default 0.25, for what pcb-flow places). Lower it only for an
    //        imported layout that's been built; DRC still holds courtyards.
    "pair_gap_mm": 1.5,
    //        room between the two parts in series with a differential pair
    //        (coupling capacitors, resistors), past their own width. Over it
    //        is the place gate's pair_parts_apart; 1.5 when left out
    "edges": [{"ref": "J1", "edge": "left", "pos": 0.5, "rot": 90}],
    //        edge in left|right|top|bottom (render-oriented: top = min y);
    //        pos 0..1 along the edge: where the part's ORIGIN sits, as a
    //        fraction of the edge's length (omit = distributed); rot optional
    "groups": [{"name": "xtal", "anchor": "Y1", "members": ["C8", "C9"],
                "template": "crystal"},
               {"name": "xtal-u1", "anchor": "U1", "members": ["Y1"],
                "pin": "5"}],
    //        template: lib/placetemplates.py's slotting for the members
    //        ("crystal": symmetric load caps, GND outboard); absent, generic
    //        pin: the anchor's pad the members sit at, as a decoupler does;
    //        absent, they go round the anchor. A crystal needs both groups,
    //        or the seed can leave it far from its chip (crystal_far). An
    //        anchor that is itself a member (Y1 here) takes no template: its
    //        members go beside its pads, each at the one it shares a net with
    //        A regulator's feedback divider and feed-forward capacitor need
    //        no group: the seed holds the R and C on its FB / ADJ / VSENSE
    //        net at that pin. A group that names one of them wins
    "backside_decoupling": false,
    //        false keeps every decoupling cap on its IC's side (place_seed)
    "keepouts": [{"rect": [x1, y1, x2, y2], "side": "front",
                  "copper": true, "name": "ant",
                  "reason": "antenna"}],   // or "poly": [[x,y], ...]
    //        "copper": true keeps tracks, vias and pours out too:
    //        keepout_gen draws the rule area, check_keepout proves it is
    //        there and empty. {"tracks": true, "pours": false} picks some.
    //        "side" front|back is that outer layer, both (the
    //        default) every copper layer; "layers": ["In1.Cu"] names them.
    //        With "copper" left out, an entry whose words say antenna or
    //        no copper is judged as true; false = parts only.
    //        "parts": "allowed" makes it copper only: the placer and the place
    //        gate let parts sit in it (the USB connector over its own pair's
    //        return path, a sensor on its pour-free island). It needs
    //        "copper"; "not_allowed" is the default.
    //        A rect that names a mounting hole (H1) or is centred on it also
    //        says how wide its screw head or washer is: check_mounting's
    //        copper_under_washer takes half its short side (#1593).
    "edge_band_mm": 0.5, "edge_band_layers": ["F.Cu", "B.Cu"],
    //        keepout_gen: a copper keep-out band this wide along the board
    //        edge, following the outline (no tracks, no vias; pours, pads
    //        and footprints allowed); layers default to every copper layer
    "finger_strip": true,
    //        a board with gold fingers (a PCIe or M.2 card) gets a copper-
    //        and via-free strip under them from keepout_gen, unasked:
    //        inner layers from the fingers' board end to the card edge,
    //        and no via anywhere in it. false leaves the strip out
    "connector_keepouts": true,
    //        an SFP, QSFP-DD or OSFP connector gets the areas its standard
    //        keeps traces out of from keepout_gen, unasked; false leaves
    //        them out, and check_keepout then judges none
    "fixed": ["H1", "H2"],
    "separation": [{"a": ["U3"], "b": ["U5"], "min_mm": 10}],
    "corridors": [{"a": "J1", "b": "U1", "width_mm": 5.5, "net": "VBUS"}],
    //        keep-clear swath between two parts; place_anneal charges any
    //        other body per mm2 of intrusion (T6 P6A-5). The place gate
    //        prints the entry to add when a power path has no room (#1874)
    "sides": [{"ref": "J1", "side": "front", "reason": "mates from the top"}]
    //        U19: the side a part MUST be assembled on. place_anneal can
    //        otherwise move a cluster to the back when that measurably wins
    //        (it prices the second reflow side, so it will not do it
    //        gratuitously); a pinned ref is never flipped. Declare it for
    //        anything the enclosure, a mating direction or a heatsink fixes.
    //        A pinned ref found on the other side fails the place gate
    //        (pinned_side_wrong); the annealer won't move it over
    "nested": [{"outer": "J3", "inner": "J2", "reason": "SFP connector in its cage"}]
    //        a part that belongs inside another's ring of pins (a pluggable
    //        connector in its cage). The place gate then judges the pair by
    //        pad copper on pad copper, not by courtyards; DRC still holds the
    //        pad and hole spacing.
    "lane_order_fixed": [{"refs": ["J401"], "reason": "the module maps its lanes"}]
    //        a lane map you may not change, because a protocol, a chip or the
    //        far side sets it. One ref for pairs looped back on that part, two
    //        for pairs between two parts. The place gate then reports crossing
    //        pairs (lane_order_crosses) as info, not as a warning. Say in
    //        reason who sets it.
    "mates": [{"ref": "J2", "mate": "onboard_flex",
               "corridor": [[x1, y1, x2, y2], [x1, y1, x2, y2]],
               "mate_refs": ["DS1"], "reason": "LCD tail lies into J2"}]
    //        a connector whose mate lies on THIS board (an FPC socket taking
    //        the flex tail of a display mounted on the board), so its mouth
    //        rightly faces inward. check_mating and the place gate then drop
    //        the board-edge rule for it and check instead that the corridor
    //        (the rectangles the flex lies over, its real outline: the wide
    //        part at the panel too) crosses the mouth face
    //        (mating_mate_misaligned) and holds no part on the connector's
    //        side but mate_refs, the footprints that are the mate itself
    //        (mating_zone_blocked). mate: onboard_flex only. Declare the
    //        same rectangles as keepouts so place_anneal keeps them clear.
  },

  // planes_gen (P7); rules_gen reads the layers too: an inner layer with a
  // pour on the copper above and below is stripline and gets solved
  // per-layer impedance widths (#323). Defaults when absent: 2-layer -> B.Cu GND pour;
  // 4-layer -> In1 GND + In2 dominant-power; high_speed references are
  // always guaranteed a plane. Optional per plane: priority (raised by
  // itself so a smaller zone inside a larger one on the layer wins),
  // min_island_mm2, clearance (mm), min_width (0.25 mm), connect "solid"
  // (pads join the pour without thermal relief, for a high-current lobe).
  // planes_gen stops on any other key. check_current (P8) compares each entry
  // with the finished board: a region off the outline or never poured is an
  // error, a pour short of it a warning. So after a resize, a moved origin or
  // a pour cut back by hand, change the entry too.
  "planes": [{"layer": "In2.Cu", "net": "+3V3",
              "region": [x1, y1, x2, y2]}],  // region optional (full board)

  // knowledge.py --select (U4): P2's machine-readable block list. Each
  // topology token keys reference/knowledge/records/ retrieval into the
  // P3/P6/P7 spawn prompts (deterministic - no declared block, no records).
  // name/block are labels only; topology is the retrieval key. U13:
  // operating_point = the block's design point as unit-suffixed dims
  // (numbers) and *_kind tokens; knowledge.py --coverage tests it against
  // each record's envelope (undeclared dim = record stays "provisional").
  // Declare what the block's mechanisms scale with: vin/vout/iout, fsw,
  // edge rate, dissipation, layer count, hard/soft switching, sync/async,
  // integrated-FET/controller, source class, control kind. Same optional
  // key on diff_pairs entries (interface slots also read impedance_ohm).
  // U14: the eight dims below are exactly what a buck block must declare to
  // reach `covered` against checklists/buck.yaml - board-level facts
  // (board_layers) are repeated per block, there are no board defaults.
  // #798: check_current judges a bulk cap's via and track at its ripple from
  // these. A buck block's fsw_khz gives the output ripple when
  // reference/converter_fsw.yaml has no row. A class-d-amp or
  // half-bridge-inverter block declares bus_net (the net its bus cap is on),
  // iout_a and duty; without them the cap stays unjudged and says why. A block
  // with no bus_net leaves every rail not declared below its vin_v unjudged.
  // #816: where the bus isn't one duty (a three-phase bridge), declare bus_irms_a
  // and bus_irms_source (where the design states it, e.g.
  // "research/power.md:91") instead; it wins over duty and must not pass iout_a.
  // #847: check_ratings matches a block's operating_point vout_v to the
  // regulator it names: a ref in name or block ("U1 AP64350 class"), or in
  // its own ref (one part) or refs (a list).
  // #355: check_converter judges a buck's or boost's inductor against its
  // peak current and the IC's limits (reference/converter_limits.yaml).
  // inductor_isat_a is the inductor's saturation current from its datasheet
  // (without it the Isat checks stay unjudged and say so); vin_max_v the
  // highest input, for the minimum on-time at the narrowest duty; inductor
  // the inductor's ref, to pick this block when two share a topology and
  // vout_v. A block that names the inductor, or the IC in ref or refs,
  // matches a rail within 5% of its vout_v (a 12 V design on a rail declared
  // 12.4 V); one that names neither must state the rail's volts.
  "blocks": [{"topology": "buck", "block": "B3", "name": "U1 AP64350 class",
              "operating_point": {"vin_v": 12, "vout_v": 5, "iout_a": 3,
                                  "pdiss_w": 0.8, "board_layers": 4,
                                  "switching_kind": "hard",
                                  "rectifier_kind": "sync",
                                  "integration_kind": "integrated-fet",
                                  "source_kind": "usb-pd"}}],

  // check_power_path (P8): a high-current path judged whole, the max-flow
  // route on net from the part "from" to the part "to" at current_a, for a
  // rise of dt_c (default: the check's --dt). The current is carried on
  // through a series part (shunt, inductor, fuse) to the net past it, listed
  // here or not. check_kelvin splits a shunt's
  // current by the paths that end at it.
  "power_paths": [{"net": "+5V", "from": "J1", "to": "U2", "current_a": 1.5,
                   "dt_c": 10}],
  // A USB-PD input's contract. check_power_path judges the VBUS path at
  // contract_a (else 3 A, flagged, when a PD sink IC is on the board);
  // sim_inrush judges the inrush against contract_v and contract_a (its
  // --contract-v/--contract-a win; else the highest switch-input rail, 3 A);
  // check_straps holds contract_v against the voltage a PD sink's CFG, SEL or
  // VSET strap asks for.
  "pd_source": {"contract_a": 3, "contract_v": 5},
  // sim_inrush: the supply lead a source is plugged in through, each a number
  // or a list (default 0.08 ohm; 0.5, 1 and 2 uH). It runs every inductance
  // at the lowest resistance given, which rings and surges the most.
  // "inputs" (check_ratings too): the connectors on a USB socket's VBUS net
  // that a supply is plugged into, and those with signals beside their rail
  // on a net another input feeds. Without it such a connector is the board's
  // output, unless it is a jack or a battery.
  // "supplies": what is really plugged into one input. The load-switch runs
  // use it too on a board with no USB. "net" is the net the lead lands on, in
  // front of any reverse-polarity FET. Give source_v when the net's "voltages" row is the peak it rings or
  // clamps to (a 36 V bench supply on a net held to 51 V); else that peak is
  // the supply, and it rings once more on top. cable_r_ohm and cable_l_uh are
  // that input's own lead (a battery's 10 cm). "why" must say where the value
  // comes from; a net nothing is plugged into stops the check.
  // "not_live": an input nobody plugs into a live supply, with the reason and
  // the name of someone other than its author who agreed. It is still
  // simulated, and its findings go to hotplug.accepted with their numbers.
  "hotplug": {"cable_r_ohm": [0.03, 0.1], "cable_l_uh": [0.5, 1, 2],
              "inputs": ["J2"],
              "supplies": [{"net": "+40V", "source_v": 36, "cable_r_ohm": 0.1,
                            "cable_l_uh": [0.5, 1],
                            "why": "requirements 11: bench supply, 36 V max"}],
              "not_live": [{"net": "+3V3", "signed_by": "a2",
                            "why": "the guide wires J1 before the supply is on"}]},
  // check_creepage: working voltages per net, read after "voltages", so an
  // entry here wins; an entry with no voltage is skipped.
  "nets": [{"net": "+12V", "voltage": 12}],
  // check_paste: the stencil foil in mm (default 0.12; --stencil-mm wins).
  "stencil_mm": 0.12,
  // RF nets. check_via_stubs judges a via stub at the net's knee (t_rise_ns
  // or rise_ps, data_rate_mbps, f_max_ghz); route_critical routes the net
  // single-ended at impedance_ohm (default 50), as it does a high_speed
  // entry with impedance_ohm that is not half of a diff pair.
  "rf": [{"net": "/RF_OUT", "impedance_ohm": 50, "f_max_ghz": 2.5}],

  // check_esd (run by hand). connectors: the refs a strike reaches (default
  // J*, P*, CN*, X*, USB*, not TP*); internal drops board-to-board ones
  // nobody touches (pin header / socket and JST ZH, SH, PH footprints, by
  // KiCad's name or EasyEDA's JST part number such as SM02B-SRSS, are
  // internal already, but one of up to 10 pins with a signal straight on an
  // IC and no clamp warns once as esd_header_unclamped until internal lists
  // it); external keeps such a ref judged; barriers: refs
  // whose lines sit behind their own isolation transformer (an RJ45 magjack
  // is found by name), recorded and not judged; exempt_nets drops nets;
  // clamps adds clamp parts the name match misses. level_kv: the IEC
  // 61000-4-2 contact level (8).
  // corridor_mm: how far a neighbour counts as in the strike's corridor
  // (else the gap where a full-length neighbour picks up corridor_v, 3.6 V,
  // at most 10 mm). victim_abs_max_v: a number or {net glob: V} (else the
  // lowest absolute maximum of a pin on the net, else 3.6 V).
  // interfaces: {net glob: usb_fs | usb_hs | usb_ss5 | usb_ss10 | usb_cc |
  // none}, the budget a clamp's capacitance is judged against (else by name;
  // USB D+/D- is taken as full speed). line_v: the line's working voltage, a
  // number or {net glob: V}, judged against the clamp's VRWM (else USB 2.0
  // VOH on D+/D-, VBUS, or the volts in a rail's name). bipolar_v: a line
  // that swings both sides of ground (E1/T1, RS-232, audio), a number or
  // {net glob: peak V}; a one-way clamp with its ground pin on ground fails
  // when the peak passes its forward drop, a two-way one when its VRWM is
  // below the peak (no line is taken as bipolar by name). Clamp ratings come
  // from reference/esd_clamps.yaml; a clamp with no row is not judged.
  "esd": {"connectors": ["J1"], "internal": ["J4"], "external": ["J5"],
          "barriers": ["J6"], "exempt_nets": ["GND"], "clamps": ["D1"], "level_kv": 8, "victim_abs_max_v": {"/USB*": 6},
          "interfaces": {"/USB_D*": "usb_hs"}, "line_v": {"/RS485*": 12},
          "bipolar_v": {"/E1_*": 3.3}},

  // check_backfeed: a regulator's bare output on a connector that also
  // carries signals warns (regulator_output_on_connector), because a host
  // there may drive the pin from its own supply. load_only: the connectors
  // where what plugs in has no supply (a sensor, a display).
  // safe_while_off: signals that may be high on a connector whose switched
  // supply is off (backfeed_unpowered), such as a module's presence pin;
  // * matches any text.
  "backfeed": {"load_only": ["J2"], "safe_while_off": ["/PRSNT*"]},

  // check_mate_pins (MECH-05): a connector and its mate. ref and one of
  // mate_ref or mate_standard are required; mate_standard: a mate with no
  // board, by its name in connector_pinmap.yaml mate_standards (gender and
  // row spacing are checked against it, #1124); mate_pcb: the mate's board, relative to this file (absent:
  // this board); mount stack (default) | flip | cable, as in
  // reference/connector_pinmap.yaml; rotation: the mate board's turn,
  // degrees CCW in the top view (0); net_map {net here: the mate's name}.
  // cable: kind ffc | fpc (type A | B) or idc | discrete (pin_map straight |
  // reversed | rows_swapped | {near pin: far pin}); ends {REF: {contact top
  // | bottom | dual, entry tabs | leads, source}} for a socket not in
  // ffc_sockets; name, length_mm, pitch_mm and part go to --wireviz.
  "mating_pairs": [{"ref": "J2", "mate_ref": "J1",
                    "mate_pcb": "mate/d.kicad_pcb", "mount": "stack",
                    "rotation": 0, "net_map": {"+3V3": "VDD"}},
                   {"ref": "J3", "mate_ref": "J1", "mount": "cable",
                    "cable": {"kind": "ffc", "type": "A", "length_mm": 100,
                              "pitch_mm": 0.5}},
                   {"ref": "Z1", "mate_standard": "zx-spectrum-edge"}],

  // check_mate_pins (MECH-06, #1590): a single-row unkeyed connector whose
  // plug can go on one pin over (shift) or turned round (reverse) and so land
  // a rail on ground or on a driven output warns, mate_shift_hazard /
  // mate_reverse_hazard. A note here says why that way is safe (a polarized
  // housing, a series diode) and quiets that way only. ref is required.
  "plug_notes": [{"ref": "J1", "shift": "polarized KK housing",
                  "reverse": "series Schottky on +5V"}],

  // route_teardrops adds them, dfm_check judges them. required: true |
  // false | null (null: true on a board with a FLEX_* area); a missing
  // teardrop is then an error (dfm_teardrop_missing). enabled: off unless
  // required. The values below are the defaults; any other key is an error.
  "teardrops": {"enabled": false, "required": null, "vias": true,
                "pth": true, "smd": false, "fine_pitch_mm": 0.65,
                "nets": ["*"], "exclude_nets": [], "length_ratio": 0.5,
                "max_length_mm": 1, "width_ratio": 1, "max_width_mm": 2,
                "filter_ratio": 0.9, "curved": false},

  // rules_gen: the smallest gap and track the brief allows, when that is
  // wider than the fab's (a house rule, a second fab). They replace the
  // fab's figures in the floor rules, the .kicad_pro and --check-dru. One
  // under the fab's is a warning and the fab's stays.
  "layout_limits": {"clearance_mm": 0.153, "track_width_mm": 0.153,
                    "why": "the brief: 6 mil gap and track"},

  // check_silk (#1599): what must be printed on the board. `required`: each
  // text, with `ref` when it goes within 10 mm of that part and `layer`
  // (F.SilkS or B.SilkS) when the side matters; case and spaces don't count,
  // and a missing one is an error. Write them at P2 from the brief and from
  // any waiver that says "marked on the board". `hazard_refs`: parts with
  // bare metal a hand can reach on a dangerous net; each needs its volts, HV
  // or DANGER within 10 mm on the silk and on its schematic sheet. A test
  // point on a net `voltages` puts at 48 V or more is judged without a line
  // here.
  "silk": {"required": [{"text": "5V ONLY", "ref": "J1", "layer": "F.SilkS",
                         "why": "12 V destroys U2"}],
           "hazard_refs": ["J2"]},

  // verify_all: a check that does not apply to this board, by its name (an
  // unknown name is an error), with reason and approved (who and when; a
  // placeholder such as TBD or <who> <when> is not an approval).
  "verification": {"not_applicable": {"check_thermal": {
                     "reason": "under 0.1 W",
                     "approved": "A. Reviewer 2026-11-14"}}},
  // release: the same waiver for the sim gate, the only one it takes.
  "release": {"not_applicable": {"sim": {
                "reason": "no analog stage",
                "approved": "A. Reviewer 2026-11-14"}}}
}
```

The board-adjacent `decoupling.json` (associations of cap -> IC power pin) is
a SEPARATE file emitted by the schematic generators (schlib
`place_ic_with_decoupling` + `Project.save(decoupling=...)`); shape:
`{"associations": [{"cap": "C1", "ic": "U1", "pin": "48", "rail": "+3V3",
"value": "100nF", "gnd": "GND", "class": "hf", "max_dist_mm": 5,
"max_loop_nh": 6, "role": "reg_input"}]}` (class/max_*/role optional;
consumed by check_decoupling, check_pdn, place_seed satellite clustering,
place_metrics). `"role": "reg_input"` goes on EVERY cap serving a switching
regulator's input pin (buck/boost VIN): check_decoupling then errors
(kind=reg_input_no_hf) unless one of them is an HF ceramic (<= 1 uF, or
explicit class "hf") within 7.5 mm of the pin. Value classes alone cannot
see a MISSING cap - a lone 22 uF at a buck VIN reads as a well-placed bulk
cap (lumina-carrier R1, rework on shipped boards). A group that passes is
then warned (kind=reg_input_hot_loop) when its best HF cap's estimated loop,
VIN pad - cap - the regulator's GND pad, is over 3 nH (#1581). Intake of an external
board should declare the role while authoring decoupling.json wherever the
BOM shows a switching regulator.

Sources for the numbers: interface budgets from research (P1 interface-spec),
currents from the power tree (P1 power-architect), impedances from
`reference/stackups.yaml` controlled_impedance tables (P2 stackup selection).
