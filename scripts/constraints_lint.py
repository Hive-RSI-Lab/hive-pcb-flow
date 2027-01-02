#!/usr/bin/env python
"""constraints_lint.py - machine-validate research fragments + merged constraints.

P1 interface fragments and the P2-merged constraints.json feed every later
script through the shapes in reference/constraints_schema.md - and a key
emitted wrong is a key the pipeline silently ignores (the interface-spec
prompt used to carry that trap as prose; lumina-carrier's P1 close validated
8 fragments by hand). This lint makes the failure class deterministic:

  errors (exit 1) - schema-shape violations in the schema-typed sections:
    section of the wrong type, non-object entry, missing required key, wrong
    value type, bad enum (coating, placement edge), and MISSPELLED keys (a
    close match >= 0.8 to a documented key, e.g. max_skew -> max_skew_mm,
    voltage -> voltages). Unreadable/invalid JSON is also an error - the
    artifact itself is broken. So is a diff pair whose two names the router
    can't pair (pair_name_unroutable, #1712).
  warnings (exit 0, advisory) - unknown keys with no close documented match:
    ad-hoc envelope prose at the top level and entry extras (the power.json
    thermal_constraints role class); scout candidates lists over the
    6-entry contract (research-component-scout.md). planes[],
    length_groups[], detours_ok[] and teardrops stop their consumer on an
    unknown key, and the warning says so. A "<word>_note(s)" key is prose, never a
    misspelling (esd's exempt_notes beside exempt_nets).
  keys starting with '_' are the comment convention (_comment, _p8_basis,
    _p2_original_*) and are allowed at every level, never reported.
  "note" and "notes" are prose on any entry or object section, with any
    value, and are never reported either - except where the consumer
    stops on unknown keys: planes[] (both), length_groups[] ("notes", which
    reads as a misspelling of its own "note" key) and teardrops (both).

Envelope aliases: power_constraints / thermal_constraints / voltage_constraints
(research-power-architect's power.json) validate as power / thermal / voltages.
Other documented envelope keys (block, candidates, decisions, rails, notes,
...) pass silently; reference/constraints_schema.md stays the human-
authoritative doc and tests/test_constraints_lint.py pins this script's
key-set to it so they cannot drift apart.

Script contract (SPEC.md section 6): argparse, JSON to stdout or --out,
ASCII, no interactivity. Exit 0 = pass (warnings advisory), 1 = errors,
2 = cannot run (missing file, empty glob).
"""
from __future__ import annotations

import argparse
import difflib
import glob as globmod
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import krt_pairs  # noqa: E402
from checklib import CheckError  # noqa: E402

SCRIPT = "constraints_lint"
CLOSE_MATCH_CUTOFF = 0.8

# --- shapes (mirror reference/constraints_schema.md; test-pinned) -----------
SECTIONS: dict[str, dict[str, dict[str, str]]] = {
    "high_speed": {
        "required": {"net": "str", "reference": "str_or_map"},
        "optional": {"k": "num", "t_rise_ns": "num",
                     "return_via_radius_mm": "num", "impedance_ohm": "num",
                     # check_via_stubs (#478)
                     "data_rate_mbps": "num", "f_max_ghz": "num",
                     "rise_ps": "num",
                     # check_return_path over a hatched plane (#1010)
                     "z0_ohm": "num", "z0_tol_pct": "num"},
    },
    "power": {
        "required": {"net": "str", "current_a": "num"},
        "optional": {"dt_c": "num", "via_amps": "num", "pdn": "bool",
                     "plane_fed": "bool", "tap_current_a": "num",
                     "overrides": "overrides",
                     # check_current: current that comes in pulses (#2093)
                     "pulse": "pulse",
                     # switch-node rules (#924, #923 point 6)
                     "min_width_mm": "num", "max_length_mm": "num", "max_area_mm2": "num", "switch_node": "switch_node",
                     # check_kelvin sense taps (#936)
                     "sense_pads": "pad_map",
                     # check_current: the parts feeding the rail and each
                     # load's current; return_net for the synthesized return
                     "source": "str_or_list", "loads": "num_map",
                     "return_net": "str",
                     # check_irdrop
                     "source_ref": "str", "sinks": "sinks", "cell_mm": "num",
                     "irdrop_mv_max": "num", "jmax_a_per_mm": "num",
                     # netlist_audit (#1639): the most volts the rail's
                     # loads take
                     "max_v": "num",
                     # check_pdn_z (pdnlib)
                     "voltage": "num", "pdn_target_mohm": "num",
                     "transient_a": "num", "ripple_pct": "num",
                     # mlcc_dcbias (#1067): effective output-capacitance
                     # floor, farads, judged on the derated parts
                     "min_cout": "num",
                     # and its ceiling (gap 10)
                     "max_cout": "num",
                     "f_max_mhz": "num", "edge_ns": "num",
                     "package": "package", "vrm": "vrm"},
    },
    "diff_pairs": {
        "required": {"p": "str", "n": "str"},
        "optional": {"base": "str", "impedance_ohm": "num", "gap_mm": "num",
                     "max_skew_mm": "num", "max_uncoupled_mm": "num",
                     "term_pair_mm": "num", "operating_point": "map",
                     # running skew (#476)
                     "max_phase_skew_mm": "num", "phase_window_mm": "num",
                     "rise_ps": "num",
                     # check_via_stubs (#478)
                     "t_rise_ns": "num", "data_rate_mbps": "num",
                     "f_max_ghz": "num",
                     # check_ratings + layoutimpl.screen: the connectors the
                     # lane goes through, held to its data rate (#2153)
                     "modulation": "str", "connectors": "str_list",
                     # check_si: the most one other pair may couple in (#2485)
                     "crosstalk_db": "num",
                     # check_diffpair: a sense pair's kind, its limits
                     "kind": "str", "coupling_factor": "num",
                     "max_sense_uncoupled_mm": "num", "max_via_asym": "num",
                     "impedance_tol_pct": "num",
                     "max_width_imbalance_pct": "num",
                     "pour_gap_mm": "num", "coplanar": "bool",
                     # route_critical: the layers the pair may use
                     "layers": "str_list"},
    },
    # via_backdrill + check_via_stubs (#478): opt-in controlled-depth drilling
    "backdrill": {
        "required": {"net": "str"},
        "optional": {"drill_mm": "num", "depth_tol_mm": "num",
                     "max_stub_mm": "num", "vendor": "str", "reason": "str",
                     "t_rise_ns": "num", "data_rate_mbps": "num",
                     "f_max_ghz": "num", "rise_ps": "num"},
    },
    # route_critical + check_via_stubs: single-ended RF nets
    "rf": {
        "required": {"net": "str"},
        "optional": {"impedance_ohm": "num", "t_rise_ns": "num",
                     "rise_ps": "num", "data_rate_mbps": "num",
                     "f_max_ghz": "num"},
    },
    # route_cleanup --snap-only leaves these nets as routed
    "length_match": {
        "required": {"nets": "str_list"},
        "optional": {"tol_mm": "num", "reason": "str"},
    },
    # check_length_groups (P8) + route_tune (P7, #324): nets (globs) held
    # to a reference net's length - DDR byte lanes, address/command
    "length_groups": {
        "required": {"nets": "str_list"},
        "optional": {"name": "str", "ref_net": "str", "ref_nets": "str_list",
                     "ref_stat": "str", "tol_mm": "num", "window_mm": "pair",
                     "max_mm": "num", "min_mm": "num",
                     "not_longer_than": "str_list", "terminals": "str_list",
                     "severity": "str", "note": "str"},
    },
    # check_detours (P8) + route_improve (P7): nets (globs) routed long on
    # purpose, with the reason and the longest track it explains
    "detours_ok": {
        "required": {"net": "str", "reason": "str", "max_mm": "num"},
        "optional": {"note": "str", "notes": "str"},
    },
    "voltages": {
        "required": {"net": "str", "voltage": "num"},
        # check_ratings (#500): a clamp on the rail bounds what a part sees;
        # max: the worst case netlist_audit's rating rules 19/39 judge (#1761)
        "optional": {"min": "num", "clamp_v": "num", "breakdown_v": "num",
                     "max": "num"},
    },
    # check_ratings (#1006): a connector pin's signal level where the
    # net carries no voltage (an off-board interface)
    "interface_levels": {
        "required": {"ref": "str", "max": "num"},
        "optional": {"min": "num", "pins": "str_list", "why": "str"},
    },
    # netlist_audit rule 41 line_input_headroom (#1572): the highest level
    # an off-board line input's source sends, judged against an ADC's
    # full scale
    "line_inputs": {
        "required": {"ref": "str"},
        "optional": {"vrms": "num", "dbv": "num", "dbu": "num",
                     "pins": "str_list", "why": "str"},
    },
    # netlist_audit rc_corner_vs_band and adc_divider_range (#1639): an
    # analog net's highest signal frequency, and the temperatures a
    # thermistor on it has to read
    "analog": {
        "required": {"net": "str"},
        "optional": {"band_hz": "num", "temp_min_c": "num",
                     "temp_max_c": "num", "why": "str"},
    },
    # sim_board (#1618): what an off-board connector's signal pins are
    # driven with, for the power in a resistor on them
    "input_drive": {
        "required": {"ref": "str", "v_high": "num"},
        "optional": {"v_low": "num", "duty": "num", "pins": "str_list",
                     "why": "str"},
    },
    "voltage_pairs": {
        "required": {"a": "str", "b": "str", "voltage": "num"},
        "optional": {"why": "str"},
    },
    "thermal": {
        "required": {"ref": "str", "power_w": "num"},
        "optional": {"net": "str", "dt_c": "num", "min_vias": "num",
                     "min_vias_in_pad": "num",
                     "airflow_lfm": "num", "airflow_m_s": "num",
                     "rating": "map", "theta_ja_c_w": "num",
                     "theta_source": "str", "theta_jb_c_w": "num",
                     "slug": "str",
                     "heatsink": "heatsink", "tj_max_c": "num",
                     "power_max_w": "num", "governor": "str",
                     "near_ok": "map", "rated": "map"},
    },
    "fet_switching": {
        "required": {"refs": "str_or_list", "vds_v": "num",
                     "current_a": "num", "fsw_khz": "num"},
        "optional": {"vg_v": "num", "dead_ns": "num", "duty": "num",
                     "rds_on_mohm": "num", "qg_nc": "num", "tr_ns": "num",
                     "tf_ns": "num", "vf_v": "num", "theta_ja_c_w": "num",
                     "tj_max_c": "num", "source": "str"},
    },
    "ripple": {
        "required": {"ref": "str", "irms_a": "num"},
        "optional": {"rated_irms_a": "num", "freq_multiplier": "num",
                     "source": "str", "irms_max_a": "num", "life_h": "num",
                     "rated_c": "num", "life_min_h": "num", "chem": "str"},
    },
    "planes": {
        "required": {"layer": "str", "net": "str"},
        "optional": {"region": "rect", "priority": "num",
                     "min_island_mm2": "num", "clearance": "num",
                     "min_width": "num", "connect": "str"},
    },
    # rules_gen: a part rated for its nets at its own pin pitch
    "package_ratings": {
        "required": {"ref": "str", "clearance_mm": "num"},
        "optional": {"why": "str", "pads_only": "bool", "layer": "str"},
    },
    # place_replicate (#482): a source channel stamped into its targets
    "channels": {
        "required": {"source": "str_or_list", "targets": "targets"},
        "optional": {"name": "str", "transform": "str", "pitch": "pair",
                     "offsets": "offsets", "origin": "pair", "route": "bool",
                     "margin_mm": "num", "reason": "str"},
    },
    # U4: P2's machine-readable block list - knowledge.py --select keys
    # record retrieval on each entry's topology token. U13: operating_point
    # = unit-suffixed dims ({vin_v: 12, edge_ns: 5, switching_kind: hard})
    # that knowledge.py --coverage tests against record envelopes.
    "blocks": {
        "required": {"topology": "str"},
        "optional": {"block": "str", "name": "str", "operating_point": "map",
                     "ref": "str", "refs": "str_list"},
    },
    # check_creepage: a net's working voltage beside voltages[]; an entry
    # without a voltage is skipped
    "nets": {
        "required": {"net": "str"},
        "optional": {"voltage": "num"},
    },
    # check_power_path + check_kelvin: a declared current from one part to
    # another across a net
    "power_paths": {
        "required": {"net": "str", "from": "str", "to": "str",
                     "current_a": "num"},
        "optional": {"dt_c": "num"},
    },
    # check_mate_pins (+ cablelib): a connector and its mate, on this board
    # or on mate_pcb, or a mate with no board (mate_standard, #1124); one of
    # mate_ref / mate_standard is needed, and check_mate_pins says so
    "mating_pairs": {
        "required": {"ref": "str"},
        "optional": {"mate_ref": "str", "mate_standard": "str",
                     "mount": "mount", "mate_pcb": "str", "rotation": "num",
                     "net_map": "str_map", "cable": "cable"},
    },
    # check_mate_pins (#1590): a single-row unkeyed plug whose shift by one
    # pin or turn-round is already handled (a polarized housing, a diode)
    "plug_notes": {
        "required": {"ref": "str"},
        "optional": {"shift": "str", "reverse": "str"},
    },
}
# sections whose consumer stops on a key it doesn't know: no note/notes
# prose there, and the unknown-key warning names the consumer
STRICT = {"planes": "planes_gen", "length_groups": "check_length_groups",
          "teardrops": "teardroplib", "detours_ok": "check_detours"}
PLACEMENT: dict[str, dict[str, dict[str, str]]] = {
    "edges": {"required": {"ref": "str", "edge": "edge"},
              "optional": {"pos": "num", "rot": "num"}},
    "groups": {"required": {"name": "str", "anchor": "str",
                            "members": "str_list"},
               # placelib: a placement template the anchor's cluster takes,
               # and the anchor's pad the members sit at
               "optional": {"template": "str", "pin": "str"}},
    # rect-or-poly requirement enforced separately
    "keepouts": {"required": {},
                 "optional": {"rect": "rect", "poly": "point_list",
                              "side": "str", "reason": "str",
                              # keepout_gen: a copper rule area too
                              "copper": "bool_or_map", "name": "str",
                              "layers": "str_list",
                              # placelib: "allowed" = copper only
                              "parts": "str"}},
    "separation": {"required": {"a": "str_list", "b": "str_list",
                                "min_mm": "num"},
                   "optional": {"reason": "str"}},
    # T6 P6A-5: consumed by place_anneal as a keep-clear cost term. It was
    # never added here, so every board declaring one drew an unknown_key
    # warning for a documented key (found in U19).
    "corridors": {"required": {"a": "str", "b": "str"},
                  "optional": {"width_mm": "num", "net": "str",
                               "reason": "str"}},
    # U19: the side a part must be assembled on. A pin, not a request - the
    # annealer never flips a pinned cluster.
    "sides": {"required": {"ref": "str", "side": "side"},
              "optional": {"reason": "str"}},
    # a connector inside its cage: the place gate judges the pair by copper
    "nested": {"required": {"outer": "str", "inner": "str"},
               "optional": {"reason": "str"}},
    # a lane map a protocol or a chip sets: the place gate then only notes
    # the crossings (lanelib). One ref for loops on a part, two for a link
    "lane_order_fixed": {"required": {"refs": "str_list"},
                         "optional": {"reason": "str"}},
    # a connector whose mate lies on the board (a display's flex tail):
    # check_mating holds it to this corridor instead of the edge rule
    "mates": {"required": {"ref": "str", "mate": "str",
                           "corridor": "rect_list"},
              "optional": {"mate_refs": "str_list", "reason": "str"}},
}
# placement's scalar keys: place_seed (a decoupling cap may go on the back
# under its IC unless false) and placelib (the courtyard margin around pads)
PLACEMENT_SCALARS = {"fixed": "str_list", "backside_decoupling": "bool",
                     "pad_margin_mm": "num",
                     # placelib: room between the two parts in series with a pair
                     "pair_gap_mm": "num",
                     # keepout_gen: copper keep-out band along the edge
                     "edge_band_mm": "num", "edge_band_layers": "str_list",
                     # keepout_gen: false = no strip under gold fingers
                     "finger_strip": "bool",
                     # keepout_gen: false = no areas under pluggable cages
                     "connector_keepouts": "bool"}
# place_judge.py: what the arrangement is scored against
PLACEMENT_JUDGE = {"required": {}, "optional": {
    "signal_layers": "str_list", "via_mm": "num", "loss": "judge_loss",
    "ambient_c": "num", "h_w_m2k": "num", "airflow_lfm": "num",
    "airflow_source": "str", "heat_source": "str"}}
OVERRIDE = {"required": {"near": "pair", "radius_mm": "num",
                         "current_a": "num"}, "optional": {"pulse": "pulse"}}
COATINGS = {"none", "soldermask", "conformal"}
EDGES = {"left", "right", "top", "bottom"}
SIDES = {"front", "back"}
MOUNTS = {"stack", "flip", "cable"}           # check_mate_pins MOUNTS
CABLE_MAPS = {"straight", "reversed", "rows_swapped"}   # cablelib MAPS
CONTACTS = {"top", "bottom", "dual"}          # cablelib socket contact side
ENTRIES = {"tabs", "leads"}                   # cablelib: where a cable enters
# entries nested inside an entry: spec -> (kind, shape). A "list" holds
# entries, an "object" is one, a "map" names each ({ref: entry}).
MICROSTRIP = {"h_mm": "num", "h": "num", "er": "num", "epsilon_r": "num"}

NESTED: dict[str, tuple[str, dict]] = {
    # sim_inrush: what is really plugged into one input
    "plug_supplies": ("list", {
        "required": {"net": "str", "why": "str"},
        "optional": {"source_v": "num", "cable_r_ohm": "num_or_list",
                     "cable_l_uh": "num_or_list"}}),
    # sim_inrush: an input nobody plugs into a live supply, and who agreed
    "plug_not_live": ("list", {"required": {"net": "str", "why": "str",
                                            "signed_by": "str"},
                               "optional": {}}),
    "microstrip": ("object", {"required": {}, "optional": MICROSTRIP}),
    "overrides": ("list", OVERRIDE),
    # check_current: refused without a source, or with rms above the peak
    "pulse": ("object", {"required": {"peak_a": "num", "width_s": "num",
                                      "rms_a": "num", "source": "str"},
                         "optional": {}}),
    # check_irdrop: the parts drawing the rail's current
    "sinks": ("list", {"required": {"ref": "str", "current_a": "num"},
                       "optional": {}}),
    # check_silk: a text, the part it goes beside, and the layer it is on
    "silk_texts": ("list", {"required": {"text": "str"},
                            "optional": {"ref": "str", "layer": "str",
                                         "why": "str"}}),
    # pdnlib: the die and package the rail feeds, and its regulator
    "package": ("object", {"required": {"l_pkg_nh": "num", "c_die_nf": "num"},
                           "optional": {"r_pkg_mohm": "num",
                                        "r_die_mohm": "num"}}),
    "vrm": ("object", {"required": {},
                       "optional": {"r_out_mohm": "num", "l_out_nh": "num",
                                    "f_bw_khz": "num"}}),
    # cablelib: the cable between a mating pair (kind discrete, ffc, fpc)
    "cable": ("object", {"required": {},
                         "optional": {"kind": "str", "type": "str",
                                      "pin_map": "pin_map", "ends": "ends",
                                      "name": "str", "part": "str",
                                      "length_mm": "num", "pitch_mm": "num"}}),
    "ends": ("map", {"required": {},
                     "optional": {"contact": "contact", "entry": "entry",
                                  "source": "str"}}),
    # place_judge: a fast pair's loss budget
    "judge_loss": ("object", {
        "required": {"db_per_mm": "num", "max_db": "num",
                     "min_rate_mbps": "num", "source": "str"},
        "optional": {"fixed_db": "num", "swap_groups": "str_lists"}}),
    # releaselib + verify_all: a gate or check declared not applicable
    "not_applicable": ("map", {"required": {"reason": "str",
                                            "approved": "str"},
                               "optional": {}}),
}
# object sections at the top level, linted like an entry
TOP_OBJECTS: dict[str, dict] = {
    "stackup": {"required": {}, "optional": {
        **MICROSTRIP, "F.Cu": "microstrip", "B.Cu": "microstrip"}},
    "enclosure": {"required": {}, "optional": {
        "box_mm": "num_list", "stl": "str_or_list", "wall_mm": "num",
        "k_w_mk": "num", "material": "str", "tg_c": "num", "room_c": "num",
        "other_w": "num", "inlet_mm2": "num", "riser_mm2": "num",
        "outlet_mm2": "num", "stack_mm": "num", "floor": "str"}},
    # check_esd: the connectors a zap enters, and how far a clamp may sit
    "esd": {"required": {}, "optional": {
        "connectors": "str_list", "internal": "str_list",
        "external": "str_list", "barriers": "str_list",
        "exempt_nets": "str_list", "clamps": "str_list", "level_kv": "num",
        "corridor_mm": "num", "corridor_v": "num",
        "victim_abs_max_v": "num_or_map", "interfaces": "str_map",
        "line_v": "num_or_map", "bipolar_v": "num_or_map"}},
    # check_backfeed: connectors whose far end has no supply of its own
    "backfeed": {"required": {}, "optional": {"load_only": "str_list",
                                              "safe_while_off": "str_list"}},
    # check_power_path + sim_inrush: the USB PD contract the input carries
    "pd_source": {"required": {}, "optional": {"contract_a": "num",
                                               "contract_v": "num"}},
    # sim_inrush: the cable a source is hot-plugged through; + check_ratings:
    # the 2-pin connectors on a USB socket's net that are inputs
    "hotplug": {"required": {}, "optional": {"cable_r_ohm": "num_or_list",
                                             "cable_l_uh": "num_or_list",
                                             "inputs": "str_list",
                                             "supplies": "plug_supplies",
                                             "not_live": "plug_not_live"}},
    # teardroplib DEFAULTS: every key it takes, and no other
    "teardrops": {"required": {}, "optional": {
        "enabled": "bool", "required": "opt_bool", "vias": "bool",
        "pth": "bool", "smd": "bool", "fine_pitch_mm": "num",
        "nets": "str_list", "exclude_nets": "str_list",
        "length_ratio": "num", "max_length_mm": "num", "width_ratio": "num",
        "max_width_mm": "num", "filter_ratio": "num", "curved": "bool"}},
    # rules_gen brief_limits: the brief's own smallest gap and track
    "layout_limits": {"required": {}, "optional": {
        "clearance_mm": "num", "track_width_mm": "num", "why": "str"}},
    # check_silk: words the board must carry, and parts that need a warning
    "silk": {"required": {}, "optional": {
        "required": "silk_texts", "hazard_refs": "str_list"}},
    "release": {"required": {},
                "optional": {"not_applicable": "not_applicable"}},
    "verification": {"required": {},
                     "optional": {"not_applicable": "not_applicable"}},
}
ENCLOSURE = TOP_OBJECTS["enclosure"]["optional"]
# read with `.get(key) or {}`, so null means "none"; check_thermal indexes
# an enclosure it finds, so that one must be an object
NULL_OK = set(TOP_OBJECTS) - {"enclosure"}
TOP_NUMBERS = {"ambient_c", "ambient_min_c",
               "stencil_mm"}      # check_paste: the stencil's thickness
# check_diffpair.SENSE_KINDS (it needs shapely, this lint does not);
# tests/test_constraints_lint.py holds the two equal
SENSE_KINDS = {"sense", "kelvin", "dc_sense", "low_frequency"}

SCHEMA_TOP_KEYS = set(SECTIONS) | set(TOP_OBJECTS) | TOP_NUMBERS | {
    "placement", "coating", "antennas", "pcb_antennas", "si", "cable_pf",
    "pin_modes", "io_supply", "ddr", "testpoints", "rf_match", "surge",
    "isolation", "mechanical", "transformers", "pinouts",
    "design_intent", "switched_loads", "rail_budget",
    "connector_pinouts", "ldo_caps", "mcu_clocks"}
PROSE_KEYS = {"note", "notes"}
ENVELOPE_ALIASES = {"power_constraints": "power",
                    "thermal_constraints": "thermal",
                    "voltage_constraints": "voltages"}
# documented envelope vocabulary (scout/refdesign/power.json + fragment
# headers) - recognized, never warned about
KNOWN_ENVELOPE = {
    "interface", "role", "research_doc", "notes", "block", "board",
    "candidates", "count", "results", "script", "source", "date",
    "generated", "recommendation", "rails", "decisions", "errata",
    "layout_notes", "open", "summary",
    # strobe drive-stage.json envelope; would otherwise close-match the U4
    # "blocks" key and misfire as a misspelling
    "subblocks",
}
SCOUT_MAX_CANDIDATES = 6
ANNOTATION_SUFFIXES = {"note", "notes", "reason", "comment", "source"}


# check_mounting.MOUNTS_BY (tests/test_check_mounting.py keeps them equal)
MOUNTS_BY = ("clip", "adhesive", "stack", "rail", "edge_card", "castellated",
             "cable", "none")
# check_mounting.ORIGINS, kept equal the same way
HOLE_ORIGINS = ("top_left", "bottom_left", "file")
SCREW_SIZES = ("M2", "M2.5", "M3", "M3.5", "M4", "M5")


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _type_ok(spec: str, v) -> bool:
    if spec == "str":
        return isinstance(v, str)
    if spec == "num":
        return _is_num(v)
    if spec == "bool":
        return isinstance(v, bool)
    if spec == "bool_or_map":
        return isinstance(v, bool) or (
            isinstance(v, dict) and all(isinstance(x, bool) for x in v.values()))
    if spec == "edge":
        return isinstance(v, str) and v in EDGES
    if spec == "side":
        return isinstance(v, str) and v in SIDES
    if spec == "str_or_map":
        return isinstance(v, str) or (
            isinstance(v, dict)
            and all(isinstance(k, str) and isinstance(x, str)
                    for k, x in v.items()))
    if spec == "str_list":
        return isinstance(v, list) and all(isinstance(x, str) for x in v)
    if spec == "rect":
        return (isinstance(v, list) and len(v) == 4
                and all(_is_num(x) for x in v))
    if spec == "rect_list":
        return isinstance(v, list) and bool(v) and all(
            _type_ok("rect", r) for r in v)
    if spec == "pair":
        return (isinstance(v, list) and len(v) == 2
                and all(_is_num(x) for x in v))
    if spec == "point_list":
        return isinstance(v, list) and all(
            isinstance(p, list) and len(p) == 2 and all(_is_num(x) for x in p)
            for p in v)
    if spec == "num_list":
        return isinstance(v, list) and bool(v) and all(_is_num(x) for x in v)
    if spec == "num_or_list":
        return _is_num(v) or _type_ok("num_list", v)
    if spec == "str_or_list":
        return isinstance(v, str) or (
            isinstance(v, list) and bool(v)
            and all(isinstance(x, str) for x in v))
    if spec == "targets":   # sheet names, or one ref list per target
        return isinstance(v, list) and bool(v) and (
            all(isinstance(x, str) for x in v)
            or all(_type_ok("str_list", x) and x for x in v))
    if spec == "offsets":   # explicit transforms {dx, dy, [rot]}
        return isinstance(v, list) and all(
            isinstance(o, dict) and set(o) <= {"dx", "dy", "rot"}
            and all(_is_num(x) for x in o.values()) for o in v)
    if spec == "switch_node":   # true, or the keys of shape
        if isinstance(v, bool):
            return True
        shape = {"ref": "str", "layer": "str", "keep_away": "str_list",
                 "keep_away_mm": "num", "hot_loop": "str_list"}
        return isinstance(v, dict) and all(
            k in shape and _type_ok(shape[k], x) for k, x in v.items())
    if spec == "pad_map":   # {"R113.1": "C114.1"}: REF.PAD to REF.PAD
        return isinstance(v, dict) and bool(v) and all(
            isinstance(x, str) and "." in x.strip(".")
            for kv in v.items() for x in kv)
    if spec == "map":       # flat scalar map (operating points): str keys,
        return isinstance(v, dict) and all(     # number/str/bool values
            isinstance(k, str) and (_is_num(x) or isinstance(x, (str, bool)))
            for k, x in v.items())
    if spec == "heatsink":  # a flat map, and rect: the land it sits on
        return isinstance(v, dict) and _type_ok(
            "map", {k: x for k, x in v.items() if k != "rect"}) and (
            "rect" not in v or _type_ok("rect", v["rect"]))
    if spec == "str_lists":     # [["TX1", "TX2"], ...]
        return isinstance(v, list) and all(_type_ok("str_list", x) for x in v)
    if spec == "num_map":   # {ref: amps}
        return isinstance(v, dict) and all(_is_num(x) for x in v.values())
    if spec == "str_map":   # {net: mate net}
        return isinstance(v, dict) and all(
            isinstance(x, str) for x in v.values())
    if spec == "num_or_map":    # one number, or {net glob: number}
        return _is_num(v) or _type_ok("num_map", v)
    if spec == "opt_bool":  # true, false, or null (decided by the consumer)
        return v is None or isinstance(v, bool)
    if spec == "mount":
        return isinstance(v, str) and v in MOUNTS
    if spec == "pin_map":   # a named map, or {pin: mate pin}
        return (isinstance(v, str) and v in CABLE_MAPS) or (
            isinstance(v, dict) and all(
                isinstance(x, (str, int)) and not isinstance(x, bool)
                for x in v.values()))
    if spec == "contact":
        return isinstance(v, str) and v in CONTACTS
    if spec == "entry":
        return isinstance(v, str) and v in ENTRIES
    if spec in NESTED:      # entries: entry() lints each one's keys
        kind = NESTED[spec][0]
        return isinstance(v, list) if kind == "list" else isinstance(v, dict)
    return False  # unknown spec = programmer error, fail loud


class _FileLint:
    """Accumulates violations for one file."""

    def __init__(self, path: str):
        self.path = path
        self.violations: list[dict] = []

    def add(self, severity: str, kind: str, msg: str, json_path: str) -> None:
        self.violations.append(checklib.violation(
            "constraints", severity, None, None, None, [], msg, SCRIPT,
            kind=kind, file=self.path, json_path=json_path))

    # -- key auditing -------------------------------------------------------
    def _unknown_key(self, key: str, known: set[str], json_path: str,
                     strict: str | None = None) -> None:
        """Misspelled (close match to a documented key) = error; else warn."""
        close = difflib.get_close_matches(
            key, sorted(known), n=1, cutoff=CLOSE_MATCH_CUTOFF)
        # "<key>_note" beside a documented key is prose about it (linux-
        # computer's length_groups_note), not a misspelling of it; nor is any
        # "<word>_notes" (esd's exempt_notes is not exempt_nets misspelled)
        stem, _, tail = key.rpartition("_")
        if close and tail in ANNOTATION_SUFFIXES and (
                stem in known or (stem and tail in PROSE_KEYS)):
            close = []
        if close:
            why = (f"{strict} stops on unknown keys" if strict
                   else "unknown keys are silently ignored by consumers")
            self.add("error", "misspelled_key",
                     f"{json_path}: unknown key '{key}' - did you mean "
                     f"'{close[0]}'? ({why})", json_path)
        elif strict:
            self.add("warning", "unknown_key",
                     f"{json_path}: key '{key}' is not in "
                     f"constraints_schema.md - {strict} stops on unknown keys",
                     json_path)
        else:
            self.add("warning", "unknown_key",
                     f"{json_path}: key '{key}' is not in "
                     "constraints_schema.md - consumers will ignore it",
                     json_path)

    def entry(self, shape: dict, entry, json_path: str,
              strict: str | None = None) -> None:
        """Validate one object entry against a required/optional key spec.

        `strict` names a consumer that stops on a key it doesn't know: there
        note/notes are no prose, and an unknown key's warning names it."""
        if not isinstance(entry, dict):
            self.add("error", "bad_entry",
                     f"{json_path}: entry must be an object, got "
                     f"{type(entry).__name__}", json_path)
            return
        known = set(shape["required"]) | set(shape["optional"])
        for key, spec in shape["required"].items():
            if key not in entry:
                self.add("error", "missing_key",
                         f"{json_path}: required key '{key}' missing",
                         json_path)
            elif not _type_ok(spec, entry[key]):
                self.add("error", "bad_type",
                         f"{json_path}.{key}: expected {spec}, got "
                         f"{json.dumps(entry[key])[:60]}", f"{json_path}.{key}")
            else:
                self._nested(spec, entry[key], f"{json_path}.{key}")
        for key, val in entry.items():
            if key.startswith("_") or key in shape["required"]:
                continue
            if key in shape["optional"]:
                spec = shape["optional"][key]
                if not _type_ok(spec, val):
                    self.add("error", "bad_type",
                             f"{json_path}.{key}: expected {spec}, got "
                             f"{json.dumps(val)[:60]}", f"{json_path}.{key}")
                else:
                    self._nested(spec, val, f"{json_path}.{key}")
            elif key in PROSE_KEYS and not strict:
                continue
            else:
                self._unknown_key(key, known, json_path, strict)
        if shape["optional"].get("pulse") == "pulse" \
                and isinstance(entry.get("pulse"), dict):
            self.pulse(entry, json_path)

    def pulse(self, row: dict, json_path: str) -> None:
        """What check_current refuses in a power row's or override's pulse
        (#2093); a missing key or a wrong type is entry()'s to report."""
        p, path = row["pulse"], f"{json_path}.pulse"
        for key in ("peak_a", "width_s", "rms_a"):
            if _is_num(p.get(key)) and not (
                    math.isfinite(p[key]) and p[key] > 0):
                self.add("error", "bad_type",
                         f"{path}.{key}: must be above 0, got {p[key]}",
                         f"{path}.{key}")
        if isinstance(p.get("source"), str) and not p["source"].strip():
            self.add("error", "bad_type",
                     f"{path}.source: say where the peak, width and rms come "
                     f"from", f"{path}.source")
        if not _is_num(p.get("peak_a")):
            return
        if _is_num(p.get("rms_a")) and p["rms_a"] > p["peak_a"]:
            self.add("error", "bad_type",
                     f"{path}.rms_a: {p['rms_a']:g} is above peak_a "
                     f"{p['peak_a']:g}", f"{path}.rms_a")
        if _is_num(row.get("current_a")) and not math.isclose(
                p["peak_a"], row["current_a"], rel_tol=1e-6):
            self.add("error", "bad_type",
                     f"{path}.peak_a: {p['peak_a']:g} must equal current_a "
                     f"{row['current_a']:g}: every other check reads the peak "
                     f"there", f"{path}.peak_a")

    def _nested(self, spec: str, val, json_path: str) -> None:
        """Lint the entries a NESTED spec holds (its type is checked)."""
        if spec not in NESTED:
            return
        kind, shape = NESTED[spec]
        if kind == "object":
            self.entry(shape, val, json_path)
        elif kind == "list":
            for i, e in enumerate(val):
                self.entry(shape, e, f"{json_path}[{i}]")
        else:   # map: {name: entry}
            for name, e in val.items():
                if not str(name).startswith("_"):
                    self.entry(shape, e, f"{json_path}.{name}")

    def section(self, name: str, value, json_path: str) -> None:
        if not isinstance(value, list):
            self.add("error", "bad_type",
                     f"{json_path}: '{name}' must be a list, got "
                     f"{type(value).__name__}", json_path)
            return
        for i, e in enumerate(value):
            self.entry(SECTIONS[name], e, f"{json_path}[{i}]",
                       STRICT.get(name))
            if name == "voltages" and isinstance(e, dict) \
                    and _is_num(e.get("max")) \
                    and _is_num(e.get("voltage")) \
                    and e["max"] < e["voltage"]:
                # #1761: `max` is a positive rail's worst case, so one
                # under `voltage` raises nothing and is likely a slip
                self.add("warning", "max_below_voltage",
                         f"{json_path}[{i}].max: {e['max']:g} is under its "
                         f"voltage {e['voltage']:g}, so the rating rules "
                         f"ignore it; `max` is for a positive rail's worst "
                         f"case", f"{json_path}[{i}].max")
            if name == "diff_pairs" and isinstance(e, dict):
                self.pair_names(e, f"{json_path}[{i}]")

    def pair_names(self, pair: dict, json_path: str) -> None:
        """#1712: the router finds a pair by its two names, so one it can't
        read is never laid as a pair, and route_critical says so only once
        its turn in the queue comes."""
        p, n = pair.get("p"), pair.get("n")
        if not (isinstance(p, str) and isinstance(n, str) and p and n) \
                or str(pair.get("kind", "")).lower() in SENSE_KINDS \
                or krt_pairs.pairs(p, n):
            return
        self.add("error", "pair_name_unroutable",
                 f"{json_path}: the router pairs nets by the end of their "
                 f"names ({krt_pairs.FORMS}) and does not pair {p} with {n}: "
                 f"{krt_pairs.advice(p, n)} in the schematic and here. A "
                 f"pair that needs no coupled run (a slow or sense pair) "
                 f"takes \"kind\": \"low_frequency\" instead", json_path)

    def placement(self, value, json_path: str) -> None:
        if not isinstance(value, dict):
            self.add("error", "bad_type",
                     f"{json_path}: 'placement' must be an object, got "
                     f"{type(value).__name__}", json_path)
            return
        for key, val in value.items():
            if key.startswith("_") or key in PROSE_KEYS:
                continue
            if key in PLACEMENT_SCALARS:
                spec = PLACEMENT_SCALARS[key]
                if not _type_ok(spec, val):
                    what = ("a list of refdes strings" if key == "fixed"
                            else spec)
                    self.add("error", "bad_type",
                             f"{json_path}.{key}: expected {what}",
                             f"{json_path}.{key}")
            elif key == "judge":
                self.entry(PLACEMENT_JUDGE, val, f"{json_path}.judge")
            elif key in PLACEMENT:
                if not isinstance(val, list):
                    self.add("error", "bad_type",
                             f"{json_path}.{key}: must be a list",
                             f"{json_path}.{key}")
                    continue
                for i, e in enumerate(val):
                    p = f"{json_path}.{key}[{i}]"
                    self.entry(PLACEMENT[key], e, p)
                    if (key == "keepouts" and isinstance(e, dict)
                            and "rect" not in e and "poly" not in e):
                        self.add("error", "missing_key",
                                 f"{p}: keepout needs 'rect' or 'poly'", p)
                    if key == "keepouts" and isinstance(e, dict):
                        self.keepout_parts(e, p)
            else:
                self._unknown_key(key, set(PLACEMENT) | set(PLACEMENT_SCALARS)
                                  | {"judge"},
                                  f"{json_path}.{key}")

    def keepout_parts(self, e: dict, p: str) -> None:
        """"parts": "allowed" makes an entry a copper keepout only. Any other
        word would be read as the default, and an entry that keeps out neither
        parts nor copper does nothing."""
        parts = e.get("parts")
        if parts is None:
            return
        if parts not in ("allowed", "not_allowed"):
            self.add("error", "bad_enum",
                     f"{p}.parts: {parts!r} is not 'allowed' or "
                     "'not_allowed' (the default)", f"{p}.parts")
            return
        cu = e.get("copper")
        keeps = any(cu.values()) if isinstance(cu, dict) else bool(cu)
        if parts == "allowed" and not keeps:
            self.add("error", "bad_value",
                     f"{p}: parts are allowed and 'copper' keeps nothing out, "
                     "so this keepout does nothing", p)

    def top(self, data) -> list[str]:
        """Lint one parsed document; returns its non-underscore top keys."""
        if not isinstance(data, dict):
            self.add("warning", "not_object",
                     f"top level is {type(data).__name__}, not an object - "
                     "no schema-typed sections to lint", "$")
            return []
        keys = [k for k in data if not k.startswith("_")]
        for key in keys:
            val = data[key]
            path = f"$.{key}"
            if key in SECTIONS:
                self.section(key, val, path)
            elif key in ENVELOPE_ALIASES:
                self.section(ENVELOPE_ALIASES[key], val, path)
            elif key == "placement":
                self.placement(val, path)
            elif key == "coating":
                if not (isinstance(val, str) and val in COATINGS):
                    self.add("error", "bad_enum",
                             f"{path}: coating must be one of "
                             f"{sorted(COATINGS)}, got {json.dumps(val)[:40]}",
                             path)
            elif key in TOP_OBJECTS:
                if val is None and key in NULL_OK:
                    pass
                elif not isinstance(val, dict):
                    self.add("error", "bad_type",
                             f"{path}: {key} must be an object", path)
                else:
                    self.entry(TOP_OBJECTS[key], val, path, STRICT.get(key))
            elif key in TOP_NUMBERS:
                if not _is_num(val):
                    self.add("error", "bad_type",
                             f"{path}: {key} must be a number", path)
            elif key == "cable_pf":
                if not (isinstance(val, dict)
                        and all(_is_num(v) and v >= 0 for v in val.values())):
                    self.add("error", "bad_type",
                             f"{path}: cable_pf must map connector refs to "
                             "picofarads", path)
            elif key == "pin_modes":
                # sim_board: {ref: {pin or function: mode}}
                if not (isinstance(val, dict) and all(
                        isinstance(m, dict) and all(isinstance(v, str)
                                                    for v in m.values())
                        for m in val.values())):
                    self.add("error", "bad_type",
                             f"{path}: pin_modes must be {{ref: {{pin: "
                             "mode}}}", path)
            elif key == "io_supply":
                # sim_board: {ref: pin number or function its I/O swings to}
                if not (isinstance(val, dict) and all(
                        isinstance(v, str) and v.strip()
                        for v in val.values())):
                    self.add("error", "bad_type",
                             f"{path}: io_supply must be {{ref: pin}}", path)
            elif key == "mechanical":
                # check_body_clash (#608): deliberate nesting, each with a why
                allow = val.get("allow_body_overlap", []) \
                    if isinstance(val, dict) else None
                if not isinstance(allow, list) or not all(
                        isinstance(e, dict) and isinstance(e.get("why"), str)
                        and e["why"].strip()
                        and isinstance(e.get("refs"), list)
                        and len(e["refs"]) == 2
                        and (e.get("up_to_mm") is None
                             or (isinstance(e["up_to_mm"], (int, float))
                                 and not isinstance(e["up_to_mm"], bool)
                                 and e["up_to_mm"] > 0))
                        for e in allow):
                    self.add("error", "bad_type",
                             f"{path}: mechanical.allow_body_overlap must be a "
                             "list of {refs: [A, B], why: text, up_to_mm?: number}", path)
                off = val.get("allow_off_board", []) \
                    if isinstance(val, dict) else None
                if not isinstance(off, list) or not all(
                        isinstance(e, dict) and isinstance(e.get("why"), str)
                        and e["why"].strip()
                        and isinstance(e.get("refs"), list) and e["refs"]
                        for e in off):
                    self.add("error", "bad_type",
                             f"{path}: mechanical.allow_off_board must be a "
                             "list of {refs: [A, ...], why: text}", path)
                so = val.get("module_standoff", []) \
                    if isinstance(val, dict) else None
                if not isinstance(so, list) or not all(
                        isinstance(e, dict) and isinstance(e.get("why"), str)
                        and e["why"].strip()
                        and isinstance(e.get("refs"), list) and e["refs"]
                        and isinstance(e.get("height_mm"), (int, float))
                        and not isinstance(e["height_mm"], bool)
                        and e["height_mm"] >= 0
                        for e in so):
                    # check_body_clash (#1187): how high a plug-in module
                    # stands off the board
                    self.add("error", "bad_type",
                             f"{path}: mechanical.module_standoff must be a "
                             "list of {refs: [A, ...], height_mm: number >= 0,"
                             " why: text}", path)
                bs = val.get("board_stack", []) \
                    if isinstance(val, dict) else None
                if not isinstance(bs, list) or not all(
                        isinstance(e, dict)
                        and all(isinstance(e.get(k), str) and e[k].strip()
                                for k in ("ref", "mate"))
                        and all(isinstance(e.get(k), (int, float))
                                and not isinstance(e[k], bool) and e[k] > 0
                                for k in ("mated_height_mm", "spacer_mm"))
                        for e in bs):
                    # check_body_clash (#2105): spacers against a mated pair
                    self.add("error", "bad_type",
                             f"{path}: mechanical.board_stack must be a list of "
                             "{ref, mate: text, mated_height_mm > 0, "
                             "spacer_mm > 0, source?, body_mm?, lift_mm?}", path)
                hl = val.get("height_limits", []) \
                    if isinstance(val, dict) else None

                def num(v):
                    return (isinstance(v, (int, float))
                            and not isinstance(v, bool) and math.isfinite(v))

                if not isinstance(hl, list) or not all(
                        isinstance(e, dict)
                        and set(e) <= {"side", "max_mm", "rect", "why"}
                        and e.get("side") in ("top", "bottom")
                        and num(e.get("max_mm")) and e["max_mm"] >= 0
                        and isinstance(e.get("why"), str) and e["why"].strip()
                        and (e.get("rect") is None
                             or (isinstance(e["rect"], list)
                                 and len(e["rect"]) == 4
                                 and all(num(v) for v in e["rect"])
                                 and e["rect"][0] != e["rect"][2]
                                 and e["rect"][1] != e["rect"][3]))
                        for e in hl):
                    # check_body_clash (#1622): the room an enclosure, a shim
                    # or a heatsink leaves over each side
                    self.add("error", "bad_type",
                             f"{path}: mechanical.height_limits must be a "
                             "list of {side: top|bottom, max_mm: number >= 0,"
                             " rect?: [x1, y1, x2, y2], why: text}", path)
                mnt = val.get("mounting") if isinstance(val, dict) else None
                if mnt is not None and not (
                        isinstance(mnt, dict)
                        and mnt.get("by") in MOUNTS_BY
                        and isinstance(mnt.get("why"), str)
                        and mnt["why"].strip()):
                    # check_mounting (#1088): how a board with no screw
                    # hole is held
                    self.add("error", "bad_type",
                             f"{path}: mechanical.mounting must be {{by: one "
                             f"of {', '.join(MOUNTS_BY)}, why: "
                             "text}", path)
                flo = val.get("floating_holes") \
                    if isinstance(val, dict) else None
                if flo is not None and not (
                        isinstance(flo, dict)
                        and isinstance(flo.get("refs"), list) and flo["refs"]
                        and all(isinstance(x, str) and x for x in flo["refs"])
                        and isinstance(flo.get("why"), str)
                        and flo["why"].strip()):
                    # check_mounting (#1775): plated holes meant to float
                    self.add("error", "bad_type",
                             f"{path}: mechanical.floating_holes must be "
                             "{refs: [ref, ...], why: text}", path)
                scr = val.get("screws") if isinstance(val, dict) else None
                if scr is not None and not (
                        isinstance(scr, list) and scr and all(
                            isinstance(e, dict)
                            and e.get("size") in SCREW_SIZES
                            and isinstance(e.get("refs"), list) and e["refs"]
                            and all(isinstance(x, str) and x
                                    for x in e["refs"])
                            for e in scr)):
                    # check_mounting: the screw each mounting hole takes
                    self.add("error", "bad_type",
                             f"{path}: mechanical.screws must be [{{size: "
                             f"one of {', '.join(SCREW_SIZES)}, refs: "
                             "[ref, ...]}, ...]", path)
                cap = val.get("outline_max_mm") \
                    if isinstance(val, dict) else None
                if cap is not None and not (
                        isinstance(cap, list) and len(cap) == 2
                        and all(num(v) and v > 0 for v in cap)):
                    # check_mounting (#1593): the size the brief caps
                    self.add("error", "bad_type",
                             f"{path}: mechanical.outline_max_mm must be "
                             "[W, H], two numbers > 0", path)
                pat = val.get("mounting_holes") \
                    if isinstance(val, dict) else None
                if pat is not None and not (
                        isinstance(pat, dict)
                        and pat.get("origin", "top_left") in HOLE_ORIGINS
                        and isinstance(pat.get("holes"), list)
                        and pat["holes"]
                        and all(isinstance(h, dict) and num(h.get("x"))
                                and num(h.get("y")) and num(h.get("drill_mm"))
                                and h["drill_mm"] > 0
                                for h in pat["holes"])):
                    # check_mounting (#1593): where the case has its bosses
                    self.add("error", "bad_type",
                             f"{path}: mechanical.mounting_holes must be "
                             "{holes: [{x, y, drill_mm > 0}, ...], origin?: "
                             f"{'|'.join(HOLE_ORIGINS)}}}", path)
                mh = val.get("mount_heights") \
                    if isinstance(val, dict) else None
                if mh is not None and not (isinstance(mh, dict) and all(
                        isinstance(e, dict)
                        and isinstance(e.get("height_mm"), (int, float))
                        and not isinstance(e["height_mm"], bool)
                        and e.get("datum", "body_underside") in (
                            "body_underside", "lead_protrusion")
                        and (e.get("tol_mm") is None
                             or (isinstance(e["tol_mm"], (int, float))
                                 and not isinstance(e["tol_mm"], bool)
                                 and e["tol_mm"] >= 0))
                        and isinstance(e.get("source"), str)
                        and e["source"].strip()
                        and isinstance(e.get("model", ""), str)
                        for e in mh.values())):
                    # check_model_fit (#1191, #980): a raised part's stated
                    # mounting height
                    self.add("error", "bad_type",
                             f"{path}: mechanical.mount_heights must be "
                             "{ref: {height_mm: number, datum?: "
                             "body_underside|lead_protrusion, tol_mm?: "
                             "number >= 0, source: text, model?: text}}",
                             path)
            elif key == "design_intent":
                # netlist_audit rules 34-35 (#1137): what no design file
                # says - a module drawn with another's symbol, a bus member
                # left unread on purpose; rule 8b (#843): a CC or left/right
                # pair crossed at a part on purpose
                def _rows(name, field):
                    rows = val.get(name, []) if isinstance(val, dict) \
                        else None
                    return isinstance(rows, list) and all(
                        isinstance(e, dict)
                        and isinstance(e.get(field), str) and e[field]
                        and isinstance(e.get("why"), str)
                        and e["why"].strip()
                        and (name != "modules" or (
                            isinstance(e.get("is"), str) and e["is"]))
                        and (name != "swaps"
                             or e.get("pair", "cc") in ("cc", "lr", "bus"))
                        for e in rows)
                if not isinstance(val, dict) or set(val) - {
                        "modules", "bus_unread", "swaps"} or not (
                        _rows("modules", "ref")
                        and _rows("bus_unread", "net")
                        and _rows("swaps", "ref")):
                    self.add("error", "bad_type",
                             f"{path}: design_intent must be {{modules: "
                             "[{ref: U1, is: <part>, why: text}], "
                             "bus_unread: [{net: N, why: text}], "
                             "swaps: [{ref: U1, pair?: cc|lr|bus, why: text}]}",
                             path)
            elif key == "connector_pinouts":
                # netlist_audit rule 37 (#1217): a connector's own pin
                # names where its symbol's are bare numbers - the pair's
                # P/N and lane order are judged against them
                if not (isinstance(val, list) and all(
                        isinstance(e, dict)
                        and isinstance(e.get("ref"), str) and e["ref"]
                        and isinstance(e.get("pins"), dict) and e["pins"]
                        and all(isinstance(n, str) and n.strip()
                                for n in e["pins"].values())
                        and isinstance(e.get("source", ""), str)
                        and not set(e) - {"ref", "pins", "source"}
                        for e in val)):
                    self.add("error", "bad_type",
                             f"{path}: connector_pinouts must be a list of "
                             "{ref: J3, pins: {pin: name}, source?: text}",
                             path)
            elif key == "pinouts":
                # check_pinouts (#1027): an off-board connector held to a row
                # of reference/connector_pinouts.yaml
                if not (isinstance(val, list) and all(
                        isinstance(e, dict)
                        and isinstance(e.get("ref"), str)
                        and (isinstance(e.get("standard"), str)
                             or ("standard" not in e and "rated_a" in e))
                        and (e.get("rated_a") is None or (
                            isinstance(e["rated_a"], (int, float))
                            and not isinstance(e["rated_a"], bool)
                            and e["rated_a"] > 0
                            and isinstance(e.get("source"), str)))
                        for e in val)):
                    self.add("error", "bad_type",
                             f"{path}: pinouts must be a list of "
                             "{ref: J8, standard: <connector_pinouts row>} "
                             "or {ref: J1, rated_a: amps, source: text}",
                             path)
            elif key == "testpoints":
                # check_testpoints (#470): probe rules and the nets in scope
                nums = {"probe_mm", "fixture_mm", "pitch_mm", "body_mm",
                        "body_h_ratio", "edge_mm", "max_via_drill_mm",
                        "min_coverage_pct"}
                ok = isinstance(val, dict) and all(
                    (k in nums and isinstance(v, (int, float))
                     and not isinstance(v, bool))
                    or (k == "fixture" and isinstance(v, bool))
                    or (k == "nets" and isinstance(v, list)
                        and all(isinstance(n, str) for n in v))
                    or k in ("note", "notes", "reason")
                    for k, v in val.items())
                if not ok:
                    self.add("error", "bad_type",
                             f"{path}: testpoints must be an object of "
                             f"{', '.join(sorted(nums))} (numbers), fixture "
                             "(bool), nets (globs)", path)
            elif key == "switched_loads":
                # netlist_audit switched_load_droop (#1093): a capacitive
                # load a bridge or switch steps, against its converter
                if not (isinstance(val, list) and all(
                        isinstance(e, dict)
                        and (isinstance(e.get("net"), str) or (
                            isinstance(e.get("nets"), list) and all(
                                isinstance(n, str) for n in e["nets"])))
                        and isinstance(e.get("capacitance_f"), (int, float))
                        and not isinstance(e.get("capacitance_f"), bool)
                        for e in val)):
                    self.add("error", "bad_type",
                             f"{path}: switched_loads must be a list of "
                             "{nets: [a, b] | net: x, capacitance_f}", path)
            elif key == "rail_budget":
                # check_rail_budget (#1118): sources, series parts and loads
                # by refdes, each an object of its terms
                ok = isinstance(val, dict) and all(
                    k in ("sources", "series", "loads", "note", "notes")
                    for k in val) and all(
                    isinstance(val.get(sec) or {}, dict) and all(
                        isinstance(e, dict)
                        for e in (val.get(sec) or {}).values())
                    for sec in ("sources", "series", "loads")) and all(
                    isinstance(e.get("rails", {}), dict) and all(
                        isinstance(x, dict)
                        for x in e.get("rails", {}).values())
                    for e in (val.get("loads") or {}).values())
                if not ok:
                    self.add("error", "bad_type",
                             f"{path}: rail_budget must be {{sources|series|"
                             "loads: {ref: {...}}}}", path)
            elif key == "rf_match":
                # check_rf_match (#488) validates its entries itself (exit 2)
                if not (isinstance(val, (list, dict))):
                    self.add("error", "bad_type",
                             f"{path}: rf_match must be a list of {{load, "
                             "zin | s1p, band_hz, z_target, c_shunt}}",
                             path)
            elif key == "surge":
                # check_surge (#492): declared cable ports
                ok = isinstance(val, dict) and isinstance(
                    val.get("ports", {}), dict) and all(
                    isinstance(x, dict) and x.get("kind") in
                    ("dc_power", "signal", "ethernet", "mains")
                    for x in (val.get("ports") or {}).values())
                if not ok:
                    self.add("error", "bad_type",
                             f"{path}: surge.ports must be {{ref: {{kind: "
                             "dc_power|signal|ethernet|mains, ...}}", path)
                for ref, x in (val["ports"].items() if ok and
                               val.get("ports") else ()):
                    m, why = x.get("cable_m", 0), x.get("no_surge")
                    if isinstance(m, bool) or not isinstance(
                            m, (int, float)) or m < 0:
                        self.add("error", "bad_type",
                                 f"{path}: surge.ports.{ref}.cable_m must be "
                                 "a length in metres", path)
                    if why is not None and (
                            not isinstance(why, str) or not why.strip()
                            or x.get("level_kv") is not None):
                        self.add("error", "bad_type",
                                 f"{path}: surge.ports.{ref}.no_surge must "
                                 "say why the port gets no surge test, and "
                                 "never beside a level_kv", path)
                # #1634: a braking motor's bus; the values exit 2 there
                regen = val.get("regen") if isinstance(val, dict) else None
                if regen is not None and not (
                        isinstance(regen, list) and all(
                            isinstance(x, dict) and x.get("net")
                            and "v_bus" in x and ("energy_j" in x or (
                                "inertia_kgm2" in x and "max_rpm" in x))
                            for x in regen)):
                    self.add("error", "bad_type",
                             f"{path}: surge.regen must be a list of {{net, "
                             "v_bus, energy_j | inertia_kgm2 + max_rpm, ...}}",
                             path)
            elif key == "mcu_clocks":
                # check_fw (#1643) validates its entries itself (exit 2)
                if not (isinstance(val, list) and all(
                        isinstance(x, dict) and x.get("ref")
                        and x.get("clock") in ("hse", "lse")
                        and x.get("mode", "crystal") in
                        ("crystal", "bypass", "internal") for x in val)):
                    self.add("error", "bad_type",
                             f"{path}: mcu_clocks must be a list of {{ref, "
                             "clock: hse|lse, mode: crystal|bypass|internal}}",
                             path)
            elif key == "isolation":
                # check_isolation (#353) validates the values itself (exit 2)
                if not (isinstance(val, dict) and isinstance(
                        val.get("domains"), dict) and isinstance(
                        val.get("barriers"), list)):
                    self.add("error", "bad_type",
                             f"{path}: isolation must have domains (object) "
                             "and barriers (list)", path)
            elif key == "ddr":
                # check_ddr_timing validates the block itself (exit 2)
                if not (isinstance(val, dict) and isinstance(
                        val.get("groups"), list)):
                    self.add("error", "bad_type",
                             f"{path}: ddr must be an object with a groups "
                             "list", path)
            elif key == "notes":
                if not isinstance(val, list):
                    self.add("error", "bad_type",
                             f"{path}: notes must be a list", path)
            elif key == "candidates":
                if isinstance(val, list) and len(val) > SCOUT_MAX_CANDIDATES:
                    self.add("warning", "scout_candidates_over",
                             f"{path}: {len(val)} candidates - the scout "
                             f"contract is max {SCOUT_MAX_CANDIDATES}; full "
                             "sweeps belong in research/raw/ via "
                             "parts_search --out", path)
            elif key in KNOWN_ENVELOPE or key in SCHEMA_TOP_KEYS:
                pass
            else:
                self._unknown_key(
                    key, SCHEMA_TOP_KEYS | set(ENVELOPE_ALIASES), path)
        return keys


def lint_file(path: Path) -> tuple[list[dict], dict]:
    fl = _FileLint(str(path).replace("\\", "/"))
    fact = {"path": fl.path, "top_keys": [], "errors": 0, "warnings": 0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        fl.add("error", "invalid_json",
               f"cannot parse {fl.path}: {type(exc).__name__}: {exc}", "$")
        data = None
    if data is not None:
        fact["top_keys"] = fl.top(data)
    fact["errors"] = sum(1 for v in fl.violations if v["severity"] == "error")
    fact["warnings"] = sum(
        1 for v in fl.violations if v["severity"] == "warning")
    return fl.violations, fact


def resolve_files(patterns: list[str]) -> list[Path]:
    files: list[Path] = []
    for pat in patterns:
        if any(c in pat for c in "*?["):
            hits = sorted(globmod.glob(pat))
            if not hits:
                raise CheckError(f"glob matched no files: {pat}")
            files.extend(Path(h) for h in hits)
        else:
            p = Path(pat)
            if not p.is_file():
                raise CheckError(f"file does not exist: {pat}")
            files.append(p)
    return files


def run(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--file", nargs="+", required=True,
                    help="research fragment / constraints.json path(s); "
                         "glob patterns are expanded")
    ap.add_argument("--out", help="write result JSON here instead of stdout")
    args = ap.parse_args(argv)
    violations: list[dict] = []
    facts: list[dict] = []
    for path in resolve_files(args.file):
        vs, fact = lint_file(path)
        violations.extend(vs)
        facts.append(fact)
    payload = checklib.report(SCRIPT, None, violations, files=facts,
                              schema_keys=sorted(SCHEMA_TOP_KEYS))
    if not any(v["severity"] == "error" for v in violations):
        payload["status"] = "pass"  # warnings are advisory
    return payload, args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
