"""waiver_bind: the release fields go on signed waivers, and only there (#2114)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import checklib  # noqa: E402
import gate  # noqa: E402
import waiver_bind  # noqa: E402

FIELDS = ("artifact", "checker_version", "expires")
NETS = ("V48_RTN", "VBUS", "SW")
OLD = "sexpr_no_uuid:" + "0" * 64


def _finding(net):
    return {"check": "check_creepage", "kind": "creepage", "severity": "error",
            "net": net, "refs": ["U22"], "pos": [1.0, 1.0], "msg": "x",
            "source": "check_creepage"}


def _wv(net, **over):
    return {"check": "check_creepage", "kind": "creepage", "net": net,
            "reason": "gap is 3.1 mm, 48 V", "approved": "kim 2026-12-01",
            **over}


class Case:
    def __init__(self, tmp: Path):
        self.board = tmp / "b.kicad_pcb"
        self.board.write_text('(kicad_pcb (version 20260101) '
                              '(generator "test"))', encoding="utf-8")
        vios = [_finding(n) for n in NETS]
        self.rep = checklib.stamp(
            {"script": "verify_all", "board": "b", "status": "violations",
             "counts": checklib.summarize(vios), "checks": {},
             "violations": vios}, self.board)
        self.report = tmp / "r.json"
        self.save()
        self.file = tmp / "w.json"

    def save(self):
        self.report.write_text(json.dumps(self.rep), encoding="utf-8")

    def put(self, *entries):
        self.file.write_text(json.dumps({"_note": "\u00b0C", "waivers": entries},
                                        indent=2, ensure_ascii=False) + "\n",
                             encoding="utf-8")

    def entries(self):
        return json.loads(self.file.read_text(encoding="utf-8"))["waivers"]

    def bind(self, *argv, expires="2099-01-01"):
        return waiver_bind.main(["--report", str(self.report), "--waivers",
                                 str(self.file), "--expires", expires, *argv])

    def gate(self, name):
        return gate.main(["--gate", name, "--report", str(self.report),
                          "--waivers", str(self.file), "--no-record"])


@pytest.fixture
def case(tmp_path):
    return Case(tmp_path)


def test_strict_gate_fails_before_and_passes_after(case, capsys):
    before = [_wv(n) for n in NETS]
    case.put(*before)
    assert case.gate("verify_release") == 1
    capsys.readouterr()
    assert case.bind() == 0
    res = json.loads(capsys.readouterr().out)
    assert [b["index"] for b in res["bound"]] == [0, 1, 2]
    assert case.gate("verify_release") == 0
    for old, new in zip(before, case.entries()):
        assert {k: new.pop(k) for k in FIELDS} == {
            "artifact": case.rep["input_digest"],
            "checker_version": checklib.CHECKER_VERSION,
            "expires": "2099-01-01"}
        assert new == old


def test_the_rest_of_the_file_is_kept_and_a_second_run_writes_nothing(
        case, capsys):
    case.put(_wv("SW"))
    assert case.bind() == 0
    text = case.file.read_text(encoding="utf-8")
    assert text.startswith('{\n  "_note": "\u00b0C"') and text.endswith("}\n")
    capsys.readouterr()
    assert case.bind(expires="2098-01-01") == 0
    res = json.loads(capsys.readouterr().out)
    assert res["already"] == [0] and not res["bound"] and not res["written"]
    assert case.file.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("bad, says", [
    (_wv("VBUS", approved=""), "lacks reason/approved"),
    (_wv("VBUS", approved="PENDING"), "placeholder"),
    (_wv("VBUS_TYPO"), "matches no finding"),
    (_wv("VBUS", artifact=OLD), "approved against artifact"),
    (_wv("VBUS", checker_version=-1), "approved under checker_version"),
    (_wv("VBUS", expires="2000-01-01"), "expired"),
    ("VBUS", "must be an object"),
])
def test_an_entry_it_may_not_bind_is_left_alone_and_named(case, capsys, bad,
                                                          says):
    case.put(_wv("SW"), bad)
    assert case.bind() == 1
    cap = capsys.readouterr()
    res = json.loads(cap.out)
    assert [b["index"] for b in res["bound"]] == [0]
    assert [s["index"] for s in res["skipped"]] == [1]
    assert says in res["skipped"][0]["problem"] and "waiver 1" in cap.err
    assert case.entries()[1] == bad


def test_rebind_takes_only_the_entry_it_names(case):
    case.put(_wv("SW", artifact=OLD), _wv("VBUS", artifact=OLD))
    assert case.bind("--rebind", "1") == 1
    first, second = case.entries()
    assert first == _wv("SW", artifact=OLD)
    assert second["artifact"] == case.rep["input_digest"]


def test_rebind_does_not_sign_an_unsigned_entry(case):
    case.put(_wv("SW", artifact=OLD, approved="TBD"))
    assert case.bind("--rebind", "0") == 1
    assert case.entries() == [_wv("SW", artifact=OLD, approved="TBD")]


def test_a_field_an_entry_has_is_kept(case):
    case.put(_wv("SW", expires="2090-05-05"))
    assert case.bind() == 0
    assert case.entries()[0]["expires"] == "2090-05-05"


def test_dry_run_writes_nothing(case, capsys):
    case.put(_wv("SW"))
    assert case.bind("--dry-run") == 0
    assert json.loads(capsys.readouterr().out)["bound"]
    assert case.entries() == [_wv("SW")]


@pytest.mark.parametrize("argv, expires", [
    ((), "2000-01-01"), ((), "someday"), (("--rebind", "7"), "2099-01-01")])
def test_a_bad_date_or_index_is_refused(case, argv, expires):
    case.put(_wv("SW"))
    assert case.bind(*argv, expires=expires) == 2
    assert case.entries() == [_wv("SW")]


def test_a_report_the_gate_would_refuse_binds_nothing(case):
    """The board changed after the report: its digest is another board's."""
    case.put(_wv("SW"))
    case.board.write_text('(kicad_pcb (version 20260102) (generator "test"))',
                          encoding="utf-8")
    assert case.bind() == 2
    assert case.entries() == [_wv("SW")]
    case.rep["script"] = "check_creepage"
    case.save()
    assert case.bind() == 2


def test_the_lenient_gate_counts_what_release_would_refuse(case, capsys):
    case.put(*[_wv(n) for n in NETS])
    assert case.gate("verify") == 0             # the grade does not change
    cap = capsys.readouterr()
    assert json.loads(cap.out)["waivers_not_release_ready"] == [0, 1, 2]
    assert "3 of 3 waiver(s) would be refused at release" in cap.err
    case.bind()
    capsys.readouterr()
    assert case.gate("verify") == 0
    cap = capsys.readouterr()
    assert "waivers_not_release_ready" not in json.loads(cap.out)
    assert "at release" not in cap.err


def test_a_dfm_report_goes_with_the_dfm_waiver_file(tmp_path):
    """#1772: without --waivers it looked for the verify file."""
    (tmp_path / "state.json").write_text("{}", encoding="utf-8")
    (tmp_path / "reports").mkdir()
    case = Case(tmp_path)
    case.rep["script"] = "dfm_check"
    case.save()
    case.file = tmp_path / "reports" / "dfm-waivers.json"
    case.put(_wv("VBUS"))
    assert waiver_bind.main(["--report", str(case.report),
                             "--expires", "2099-01-01"]) == 0
    assert set(FIELDS) <= set(case.entries()[0])


def test_release_tools_are_the_strict_gates_tools():
    gates = gate.load_gates(gate.DEFAULT_GATES)
    assert {g["tool"] for g in gates.values() if g.get("strict")} \
        == set(gate.RELEASE_TOOLS)
    assert set(waiver_bind.RELEASE_GATE.values()) \
        == {n for n, g in gates.items() if g.get("strict")}


def test_the_playbook_step_uses_real_options():
    row = next(l for l in (ROOT / "docs" / "playbook.md").read_text(
        encoding="utf-8").splitlines() if "waiver_bind.py" in l)
    src = (ROOT / "scripts" / "waiver_bind.py").read_text(encoding="utf-8")
    step = re.search(r"waiver_bind\.py ([^`]+)`", row).group(1)
    opts = re.findall(r"--[a-z-]+", step)
    assert opts and all(f'"{o}"' in src for o in opts)
