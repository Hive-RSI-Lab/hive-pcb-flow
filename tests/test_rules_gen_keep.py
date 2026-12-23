"""A rules_gen rerun keeps the DRU rules it did not write (#1580 item 4)."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

HAND = ('# keep the RF feed away\n'
        '(rule "my_rf_clearance"\n'
        '\t(constraint clearance (min 0.5mm))\n'
        '\t(condition "A.NetName == \'RF)\'"))\n')
IMPORT = '(rule eagle_class_hv\n\t(constraint clearance (min 1mm)))\n'


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPTS / "rules_gen.py"),
                           "--layers", "4", *map(str, args)],
                          capture_output=True, text=True, timeout=120)


def _gen(tmp_path, dru):
    out = tmp_path / "r.json"
    res = _run("--out-dru", dru, "--out", out)
    assert res.returncode == 0, res.stdout + res.stderr
    return json.loads(out.read_text())


def test_hand_added_rule_survives_two_reruns_and_stays_last(tmp_path):
    dru = tmp_path / "b.kicad_dru"
    _gen(tmp_path, dru)
    generated = dru.read_text()
    dru.write_text(generated + HAND)
    for _ in range(2):
        assert _gen(tmp_path, dru)["kept_rules"] == ["my_rf_clearance"]
        assert dru.read_text() == generated + HAND


def test_import_only_rules_go_below_the_design_rules(tmp_path):
    dru = tmp_path / "b.kicad_dru"
    dru.write_text("(version 1)\n" + IMPORT)
    assert _gen(tmp_path, dru)["kept_rules"] == ["eagle_class_hv"]
    text = dru.read_text()
    assert text.count("eagle_class_hv") == 1
    assert text.index('"aiee_silk_width_floor"') < text.index("eagle_class_hv")


def test_stale_generated_rule_is_still_replaced(tmp_path):
    dru = tmp_path / "b.kicad_dru"
    dru.write_text('(version 1)\n(rule "aiee_pwr_width_OLD"\n'
                   '\t(constraint track_width (min 3mm)))\n')
    assert _gen(tmp_path, dru)["kept_rules"] == []
    assert "aiee_pwr_width_OLD" not in dru.read_text()


def test_unreadable_dru_is_left_alone(tmp_path):
    dru = tmp_path / "b.kicad_dru"
    broken = '(version 1)\n(rule "mine"\n\t(constraint clearance (min 1mm))\n'
    dru.write_text(broken)
    res = _run("--out-dru", dru)
    assert res.returncode == 2 and "unbalanced" in res.stdout
    assert dru.read_text() == broken
