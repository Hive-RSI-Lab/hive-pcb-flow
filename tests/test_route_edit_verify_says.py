"""route_edit's verify says what sits where a via it laid is missing.

#2100: "via at (x, y) not in saved board" threw a whole maze pass away, and
the message didn't say whether the via was gone or had come out with another
net, kind or size.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parent / "scripts" / "lib"))

import route_edit  # noqa: E402
from test_route_finish import _board, _seg  # noqa: E402

VIA = ('  (via (at 5 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu")'
       ' (net "GND") (uuid "00000000-0000-0000-0000-00000000bb01"))\n')


def _op(net="GND", size=0.6, at=(5, 5)):
    return {"op": "add_via", "net": net, "at": list(at), "size": size,
            "drill": 0.3}


def test_a_missing_via_says_what_is_there(tmp_path):
    pcb = _board(tmp_path, VIA)
    assert route_edit._verify(pcb, [_op()]) == []
    wrong = [_op(net="SIG"), _op(size=0.5), _op(at=(9, 9))]
    said = route_edit._verify(pcb, wrong)
    assert len(said) == 3
    assert all("not in saved board" in s for s in said)
    assert all(", there: GND through 0.6/0.3" in s for s in said[:2])
    # k5346: a via nothing of its own net touches comes out on another net
    assert "no track or pad of SIG touches it" in said[0]
    assert said[1].endswith("0.6/0.3")
    joined = _board(tmp_path, VIA + _seg(5, 5, 9, 5, 0.3, "F.Cu", "SIG"))
    assert route_edit._verify(joined, wrong[:1])[0].endswith("0.6/0.3")
    assert said[2].endswith(", no via there")
