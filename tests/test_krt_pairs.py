"""lib/krt_pairs.py: which two names KiCadRoutingTools routes as a pair (#1712)."""
from __future__ import annotations

import ast
import itertools
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))
import env  # noqa: E402
import krt_pairs  # noqa: E402

PAIRED = [("/A_P", "/A_N"), ("TXP", "TXN"), ("D0+", "D0-"),
          ("/USB_DP", "/USB_DM"), ("/USB_DP", "/USB_DN"),
          ("USB_DPLUS", "USB_DMINUS"), ("CLK_P0", "CLK_N0"),
          ("CK_t", "CK_c"), ("DQS0_t_A", "DQS0_c_A"), ("CK_T0", "CK_C0"),
          ("/D+_L", "/D-_L"), ("ADC_MISO-P", "ADC_MISO-N"),
          ("/CK.P", "/CK.N"),
          ("Net-(U12-GPIO19{slash}USB_D+)", "Net-(U12-GPIO20{slash}USB_D-)")]
# (p, n, the names to use instead)
UNPAIRED = [("CLK_ACP", "CLK_ACM", ("CLK_AC_P", "CLK_AC_N")),
            ("/adc/ADC_INP", "/adc/ADC_INM", ("/adc/ADC_IN_P",
                                              "/adc/ADC_IN_N")),
            ("/CANH", "/CANL", ("/CAN_P", "/CAN_N")),
            ("SIG_POS", "SIG_NEG", ("SIG_P", "SIG_N")),
            ("SIGPLUS", "SIGMINUS", ("SIG_P", "SIG_N")),
            ("TX_P_C1", "TX_N_C1", ("TX_C1_P", "TX_C1_N")),
            ("LVDSA3", "LVDSB3", ("LVDS3_P", "LVDS3_N")),
            ("/a/CLK_P", "/b/CLK_N", None), ("/FOO", "/BAR", None),
            ("CLK_P", "CLK-", None), ("Net-(U1-P)", "Net-(U1-N)", None),
            ("Net-(U1-A{slash}D+)", "Net-(U2-B{slash}D-)", None)]


@pytest.mark.parametrize("p,n", PAIRED)
def test_names_the_router_pairs(p, n):
    assert krt_pairs.pairs(p, n) and krt_pairs.pairs(n, p)
    assert krt_pairs.half(p)[1] and not krt_pairs.half(n)[1]


@pytest.mark.parametrize("p,n,new", UNPAIRED)
def test_names_it_does_not_pair_and_what_to_call_them(p, n, new):
    assert not krt_pairs.pairs(p, n)
    if new or p != "CLK_P":
        assert krt_pairs.rename(p, n) == new
    assert "ename" in krt_pairs.advice(p, n) or new is None


def test_the_rule_is_the_installed_routers_own():
    """Every name out of these parts gets KRT's own answer, so a new KRT
    with another rule fails here and not on a board."""
    krt = env.find_krt()
    src = krt and next((p for p in (krt / "net_queries.py",
                                    krt.parent / "net_queries.py")
                        if p.is_file()), None)
    if not src:
        pytest.skip("KiCadRoutingTools is not installed")
    text = src.read_text(encoding="utf-8")
    fn = next(x for x in ast.parse(text).body
              if isinstance(x, ast.FunctionDef)
              and x.name == "extract_diff_pair_base")
    ns: dict = {}
    exec("from typing import *\n" + ast.get_source_segment(text, fn), ns)
    theirs = ns["extract_diff_pair_base"]
    ends = ["P", "N", "_P", "_N", "+", "-", "DP", "DM", "DN", "dp", "D+",
            "DPLUS", "Dminus", "_t", "_C", "_t_A", "_c_B0", "_TA", "_c1",
            "_P0", "_N12", "-P", "-N", ".P", ".N", "+_L", "-_L", "--", "-+", "M", "H", "L", "_POS",
            "n", ""]
    stems = ["", "A", "/x/CLK", "clk", "USB_", "LC", "RX3", "T_C_S", "U1-"]
    names = [s + e for s, e in itertools.product(stems, ends)]
    names += [f"Net-({n})" for n in names]
    names += [f"Net-(U1-GPIO19{{slash}}{n})" for n in names[:len(ends) * 9]]
    names += [x for row in PAIRED + UNPAIRED for x in row[:2]]
    wrong = {n: (krt_pairs.half(n), theirs(n)) for n in names
             if krt_pairs.half(n) != theirs(n)}
    assert not wrong
