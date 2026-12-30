"""ignored_list.py: the rules set to ignore and the parts with no silk name
are listed before a person is asked for a yes."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import ignored_list as il  # noqa: E402

PCB = """(kicad_pcb (version 20240108) (generator "test")
  (footprint "R_0603" (layer "F.Cu") (at 10 10)
    (property "Reference" "R1" (at 0 -1.5) (layer "F.SilkS")
      (effects (font (size 1 1) (thickness 0.15)))))
  (footprint "R_0603" (layer "F.Cu") (at 20 10)
    (property "Reference" "R2" (at 0 -1.5) (layer "F.SilkS") (hide yes)
      (effects (font (size 1 1) (thickness 0.15)))))
  (footprint "C_0603" (layer "F.Cu") (at 30 10)
    (property "Reference" "C1" (at 0 -1.5) (layer "F.Fab")
      (effects (font (size 1 1) (thickness 0.15)))))
  (footprint "MountingHole" (layer "F.Cu") (at 40 10)
    (property "Reference" "" (at 0 -1.5) (layer "F.SilkS")
      (effects (font (size 1 1) (thickness 0.15)))))
)
"""

DRU = """(version 1)
(rule "floor_clearance"
  (constraint clearance (min 0.15mm)))
(rule "antenna_keepout"
  (severity ignore)
  (constraint clearance (min 1mm)))
(rule bare_name (severity ignore) (constraint track_width (min 0.2mm)))
"""


def project(tmp_path, drc=None, erc=None, excl=None):
    pro = {"board": {"design_settings": {
               "rule_severities": drc or {},
               "drc_exclusions": excl or []}},
           "erc": {"rule_severities": erc or {}, "erc_exclusions": []}}
    p = tmp_path / "b.kicad_pro"
    p.write_text(json.dumps(pro), encoding="utf-8")
    return p


def test_planted_ignored_rule_and_unnamed_part_are_listed(tmp_path, capsys):
    pro = project(tmp_path, drc={"clearance": "ignore",
                                 "track_width": "error"})
    (tmp_path / "b.kicad_pcb").write_text(PCB, encoding="utf-8")
    assert il.main(["--pro", str(pro)]) == 0
    out = capsys.readouterr().out
    assert "1 rule(s) this board switches off" in out
    assert "DRC clearance" in out
    assert "track_width" not in out
    assert "R2 (hidden)" in out
    assert "C1 (on F.Fab)" in out
    assert "no reference at all" in out
    assert "R1" not in out


def test_who_set_each_rule(tmp_path):
    pro = project(tmp_path,
                  drc={"lib_footprint_issues": "ignore",
                       "missing_courtyard": "ignore",
                       "silk_overlap": "ignore"},
                  erc={"lib_symbol_issues": "ignore",
                       "pin_not_connected": "ignore"})
    res = il.collect(pro, None, None)
    by = {(r["kind"], r["rule"]): r["by"] for r in res["rules_ignored"]}
    assert by == {("drc", "lib_footprint_issues"): "pcb-flow",
                  ("drc", "missing_courtyard"): "kicad",
                  ("drc", "silk_overlap"): "board",
                  ("erc", "lib_symbol_issues"): "pcb-flow",
                  ("erc", "pin_not_connected"): "board"}


def test_standard_is_what_board_init_writes():
    import inspect

    import board_init
    src = inspect.getsource(board_init.build_pro)
    rules = [r for kind in ("drc", "erc") for r in il.STANDARD[kind]]
    for rule in rules:
        assert f'"{rule}": "ignore"' in src
    assert src.count('"ignore"') == len(rules)


def test_dru_rules_set_to_ignore(tmp_path, capsys):
    pro = project(tmp_path)
    (tmp_path / "b.kicad_dru").write_text(DRU, encoding="utf-8")
    assert il.dru_ignored(DRU) == ["antenna_keepout", "bare_name"]
    assert il.main(["--pro", str(pro)]) == 0
    out = capsys.readouterr().out
    assert "2 custom rule(s) set to ignore" in out
    assert "antenna_keepout" in out and "floor_clearance" not in out
    assert "no board read" in out


def test_exclusions_are_listed(tmp_path, capsys):
    pro = project(tmp_path, excl=["clearance|100|200|aaa|bbb"])
    assert il.main(["--pro", str(pro)]) == 0
    assert "DRC clearance|100|200|aaa|bbb" in capsys.readouterr().out


def test_unreadable_project_is_exit_2(tmp_path, capsys):
    assert il.main(["--pro", str(tmp_path / "none.kicad_pro")]) == 2
    bad = tmp_path / "b.kicad_pro"
    bad.write_text("{not json", encoding="utf-8")
    assert il.main(["--pro", str(bad)]) == 2
