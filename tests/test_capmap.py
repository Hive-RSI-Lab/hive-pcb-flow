"""The capability map (scripts/capmap.py, eng/CAPABILITIES.md).

The committed map's stable fields (kind, id, domains, parent) must be what
the scan finds now, so a tool added, renamed, removed or reparented without
`bin/pcb-flow capmap --write` fails CI here; its tests column and summaries
may lag without failing. Every tool
the map lists must name its general parent: a new check, calc, sim or engine
with none fails until it declares one (`Parent:` in its docstring, `parent=`
on an eng calc, or a line in reference/capmap.yaml). The rest pins the
scanner on a scratch tree.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import capmap  # noqa: E402

@lru_cache(maxsize=1)
def _repo_scan() -> tuple:
    return tuple(capmap.scan(REPO))


FIX = "run `bin/pcb-flow capmap --write` and commit eng/CAPABILITIES.md"


def test_map_is_current():
    path = REPO / capmap.OUT
    assert path.exists(), f"{capmap.OUT} is missing: {FIX}"
    assert capmap.is_current(path.read_text(), list(_repo_scan())), (
        f"{capmap.OUT} is stale: {FIX}")


def test_every_tool_names_its_general_parent():
    missing = [it["id"] for it in _repo_scan()
               if it["parent"] == capmap.UNDECLARED]
    assert not missing, (
        f"these tools name no general parent: {missing}. Add a `Parent:` line "
        "to the module docstring (or parent= on an eng calc): the law, method "
        "or engine the tool is one case of (docs/README.md, 'Be critical of "
        "the tools').")


def test_every_registered_check_is_mapped():
    ids = {it["id"] for it in _repo_scan()}
    regs = {p.stem for p in (REPO / "scripts" / "checks.d").glob("*.yaml")}
    assert regs - ids == set(), (
        "a check registered in scripts/checks.d is not in the map: add its "
        "script to a `scan:` rule in reference/capmap.yaml")


def _tree(tmp_path: Path, files: dict[str, str], cfg: str) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (tmp_path / "reference").mkdir(exist_ok=True)
    (tmp_path / "reference" / "capmap.yaml").write_text(cfg)
    (tmp_path / "tests").mkdir(exist_ok=True)
    return tmp_path


CFG = """\
version: 1
scan:
  - {glob: "scripts/check_*.py", kind: check}
  - {names: [lib/heat], kind: engine}
domains:
  thermal: [heat, thermal]
  power: [rail]
parents:
  check_rail: Kirchhoff's voltage law along a supply path
"""


def test_scan_reads_docstrings_yaml_and_tests(tmp_path):
    root = _tree(tmp_path, {
        "scripts/check_rail.py": '"""check_rail.py - every rail stays up.\\n\\nMore."""\n',
        "scripts/check_hot.py": ('"""check_hot.py - parts too hot. Second sentence.\\n\\n'
                                 'Parent: heat conduction\\nDomains: thermal, mechanical\\n"""\n'),
        "scripts/lib/heat.py": '"""heat.py - a heat solver."""\n',
        "tests/test_check_rail.py": "import check_rail\n",
        "tests/test_other.py": "from heat import solve\n",
    }, CFG)
    items = {it["id"]: it for it in capmap.scan(root)}
    assert set(items) == {"check_rail", "check_hot", "lib/heat"}
    rail, hot, heat = items["check_rail"], items["check_hot"], items["lib/heat"]
    assert rail["summary"] == "every rail stays up."
    assert rail["parent"] == "Kirchhoff's voltage law along a supply path"
    assert rail["domains"] == ["power"] and rail["domains_inferred"]
    assert rail["tests"] == ["tests/test_check_rail.py"]
    assert hot["summary"] == "parts too hot."
    assert hot["parent"] == "heat conduction"        # docstring wins
    assert hot["domains"] == ["mechanical", "thermal"] and not hot["domains_inferred"]
    assert hot["tests"] == []
    assert heat["kind"] == "engine" and heat["parent"] == capmap.UNDECLARED
    assert heat["tests"] == ["tests/test_other.py"]
    text = capmap.render(list(items.values()))
    assert "`lib/heat`" in text.split("## No declared parent")[1]
    assert "`check_hot`" in text.split("## No test names them")[1]
    assert capmap.render(capmap.scan(root)) == capmap.render(capmap.scan(root))


CFG_CHECKS = CFG.replace("  - {names: [lib/heat], kind: engine}\n", "")


def test_check_mode_and_stale_config(tmp_path, capsys):
    root = _tree(tmp_path, {"scripts/check_rail.py": '"""x - y."""\n'}, CFG_CHECKS)
    assert capmap.main(["--root", str(root), "--check"]) == 1
    assert capmap.main(["--root", str(root), "--write"]) == 0
    assert capmap.main(["--root", str(root), "--check"]) == 0
    # a new test or a reworded summary changes the file but not the check
    (root / "tests" / "test_check_rail.py").write_text("check_rail\n")
    (root / "scripts" / "check_rail.py").write_text('"""x - reworded."""\n')
    assert capmap.main(["--root", str(root), "--check"]) == 0
    # so does a rewording that changes the domains guessed from the summary
    (root / "scripts" / "check_rail.py").write_text('"""x - a heat path, reworded."""\n')
    assert capmap.main(["--root", str(root), "--check"]) == 0
    # a new tool, or a tool reparented, does
    (root / "scripts" / "check_new.py").write_text(
        '"""x - z.\n\nParent: a law"""\n')
    assert capmap.main(["--root", str(root), "--check"]) == 1
    assert capmap.main(["--root", str(root), "--write"]) == 0
    (root / "scripts" / "check_new.py").write_text(
        '"""x - z.\n\nParent: another law"""\n')
    assert capmap.main(["--root", str(root), "--check"]) == 1
    assert capmap.main(["--root", str(root), "--write"]) == 0
    # a yaml parent for a tool not on this branch is a warning, not a failure
    (root / "scripts" / "check_rail.py").unlink()
    capsys.readouterr()
    assert capmap.main(["--root", str(root), "--write"]) == 0
    assert capmap.main(["--root", str(root), "--check"]) == 0
    assert "check_rail" in capsys.readouterr().err


def test_pick_orders_undeclared_and_untested_first(tmp_path, capsys):
    root = _tree(tmp_path, {
        "scripts/check_rail.py": '"""x - y."""\n',
        "scripts/check_bare.py": '"""x - z."""\n',
        "tests/test_check_rail.py": "check_rail\n",
    }, CFG_CHECKS)
    got = capmap.pick(capmap.scan(root), 5)
    assert [g["id"] for g in got] == ["check_bare"]
    assert "no declared general parent" in got[0]["why"]


REGISTRY = '''\
from dataclasses import dataclass
from typing import Callable

@dataclass
class Calc:
    name: str
    fn: Callable
    doc: str

_C = {}

def calc(name, *, parent, source):
    def deco(fn):
        _C[name] = (Calc(name, fn, fn.__doc__ or ""), parent, source)
        return fn
    return deco

def _load():
    from eng.calcs import digital  # noqa: F401

def get(name):
    _load()
    return _C[name][0]

def describe():
    _load()
    return [{"name": n, "parent": p, "source": s, "params": {}}
            for n, (_, p, s) in sorted(_C.items())]
'''

DIGITAL = '''\
from eng.calcs._registry import calc

@calc("i2c", parent="RC rise time between logic thresholds", source="UM10204")
def i2c(vdd, cb):
    """Pull-up window for an I2C bus."""
    return {}

@calc("rc", parent="first-order RC response", source="textbook")
def rc_step(r, c):
    """RC step response."""
    return {}
'''


def test_eng_registry_rows_and_their_own_tests(tmp_path, monkeypatch):
    root = _tree(tmp_path, {
        "eng/__init__.py": "",
        "eng/calcs/__init__.py": "",
        "eng/calcs/_registry.py": REGISTRY,
        "eng/calcs/digital.py": DIGITAL,
        "eng/units.py": '"""units.py - numbers from notation.\\n\\nParent: notation"""\n',
        # runs i2c by name and calls rc_step by its symbol
        "eng/tests/test_eng_calcs.py": ("from eng import calcs\n"
                                        "calcs.run(\'i2c\', {})\n"
                                        "calcs.digital.rc_step(1, 2)\n"),
        # quotes "i2c" and "rc" but does not import eng.calcs: not credited
        "tests/test_bus.py": "BUSES = [\'i2c\', \'rc\']\nfrom lib import engcalc\n",
    }, "version: 1\nscan:\n  - {glob: \"eng/**/*.py\", kind: eng}\n"
       "skip: [\"eng/tests/*\", \"eng/__init__.py\", \"eng/calcs/__init__.py\","
       " \"eng/calcs/_registry.py\"]\ndomains: {}\nparents: {}\n")
    for mod in [m for m in sys.modules if m == "eng" or m.startswith("eng.")]:
        monkeypatch.delitem(sys.modules, mod)
    items = {it["id"]: it for it in capmap.scan(root)}
    for mod in [m for m in sys.modules if m == "eng" or m.startswith("eng.")]:
        monkeypatch.delitem(sys.modules, mod)
    assert set(items) == {"eng.calcs:i2c", "eng.calcs:rc", "eng/units"}
    i2c, rc = items["eng.calcs:i2c"], items["eng.calcs:rc"]
    assert i2c["kind"] == "eng-calc" and i2c["domains"] == ["digital"]
    assert i2c["parent"] == "RC rise time between logic thresholds"
    assert i2c["file"] == "eng/calcs/digital.py"
    assert i2c["tests"] == ["eng/tests/test_eng_calcs.py"]
    assert rc["tests"] == ["eng/tests/test_eng_calcs.py"]
    assert items["eng/units"]["parent"] == "notation"
    assert "fn" not in i2c


def test_domains_match_whole_words():
    vocab = {"signal-integrity": ["si", "via"], "power": ["regulator"]}
    assert capmap.infer_domains("single viable", vocab) == []
    assert capmap.infer_domains("si vias", vocab) == ["signal-integrity"]
    assert capmap.infer_domains("two regulators", vocab) == ["power"]
    # an entry of several words is matched as a run of words
    vocab = {"signal-integrity": ["via_stub"], "parts": ["abs_max"]}
    assert capmap.infer_domains("count the via_stubs", vocab) == ["signal-integrity"]
    assert capmap.infer_domains("a via, then a stub", vocab) == []
    assert capmap.infer_domains("an abs_max table", vocab) == ["parts"]


def test_empty_config_is_a_scan_error(tmp_path):
    root = _tree(tmp_path, {"scripts/check_rail.py": '"""x - y."""\n'}, "")
    assert capmap.main(["--root", str(root), "--check"]) == 2
