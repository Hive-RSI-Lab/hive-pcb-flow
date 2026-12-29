"""krt_pairs.py - which two net names KiCadRoutingTools routes as a pair.

KRT's route_diff takes no list of pairs. It reads the end of every net name
and couples two nets whose names differ only there, so a pair declared in
constraints.json under other names (CANH/CANL, CLK_ACP/CLK_ACM) is never
routed, whatever the constraints say (#1712).

`half` is KRT 0.25.3's own rule (net_queries.extract_diff_pair_base),
copied so that constraints_lint can ask without KRT installed.
tests/test_krt_pairs.py runs both over the same names when KRT is there.
"""
from __future__ import annotations

import os
import re

FORMS = "_P/_N, -P/-N, .P/.N, P/N, DP/DM, +/-, _t/_c"


def half(net: str) -> tuple[str, bool, str] | None:
    """(base, is_positive, style) of one net of a pair; None when KRT sees
    no pair in the name. Two nets pair when base and style are the same."""
    ref_sep = -1    # the "-" after the part in Net-(U1-P), not a polarity's
    if net.startswith("Net-(") and net.endswith(")"):
        net = net[5:-1]
        ref_sep = net.find("-")
        path = net.replace("{slash}", "/")
        if "/" in path:     # the pin path's leaf, kept to its own part
            ref = path.split("-", 1)[0]
            net, ref_sep = f"{ref}-{path.rsplit('/', 1)[-1]}", len(ref)
    if not net:
        return None
    for rx, plus in ((r"^(.*?)D(PLUS|MINUS)$", "PLUS"),
                     (r"^(.*?)D([PMN])$", "P")):
        m = re.match(rx, net, re.I)
        if m and not m[1][-1:].isalpha():
            return m[1] + "D", m[2].upper() == plus, "DP"
    m = re.match(r"^(.+)_([PN])(\d+)$", net)
    if m:
        return f"{m[1]}_X{m[3]}", m[2] == "P", "_P"
    if net.endswith(("_P", "_N")):
        return net[:-2], net[-1] == "P", "_P"
    if len(net) > 2 and net[-1] in "PN" and net[-2] in "-." \
            and len(net) - 2 != ref_sep:
        return net[:-2], net[-1] == "P", net[-2] + "P"
    if len(net) > 1 and net[-1] in "PN" \
            and (net[-2] in "0123456789_" or net[-2].isupper()):
        return net[:-1], net[-1] == "P", "P"
    # "Net-(BZ1-+)" is a two-pin part's + pin, not half of a pair
    if net[-1] in "+-" and net[-2:] not in ("-+", "--"):
        return net[:-1], net[-1] == "+", "+"
    m = re.match(r"^(.+?)([+-])(_[A-Za-z0-9_]*)$", net)
    if m and m[1][-1] not in "+-":
        return m[1] + m[3], m[2] == "+", "+"
    m = re.match(r"^(.+)_([tc])_(.+)$", net, re.I)
    if m:
        return f"{m[1]}_X_{m[3]}", m[2].lower() == "t", "_t"
    m = re.match(r"^(.+)_([tc])([A-Za-z0-9])$", net, re.I)
    if m:
        return f"{m[1]}_X{m[3]}", m[2].lower() == "t", "_t"
    if net[-2:].lower() in ("_t", "_c"):
        return net[:-2], net[-1].lower() == "t", "_t"
    return None


def pairs(p: str, n: str) -> bool:
    """True when KRT couples p and n (in either order)."""
    a, b = half(p), half(n)
    return bool(a and b and (a[0], a[2]) == (b[0], b[2]) and a[1] != b[1])


def rename(p: str, n: str) -> tuple[str, str] | None:
    """Names KRT does pair, kept as near to p and n as they go:
    CLK_ACP/CLK_ACM -> CLK_AC_P/CLK_AC_N. None when p and n share no stem."""
    stem = os.path.commonprefix([p, n])
    # what follows the polarity in both, from a "_" or a trailing number on
    # (the "US" that PLUS and MINUS share is no such tail)
    tail = os.path.commonprefix([p[len(stem):][::-1],
                                 n[len(stem):][::-1]])[::-1]
    m = re.search(r"_.*$|\d+$", tail)
    tail = m[0] if m else ""
    if "/" in p[len(stem):] + n[len(stem):]:
        return None
    base = stem.rstrip("_") + tail
    if not base or base.endswith("/") or "(" in base:   # KiCad's own Net-(...)
        return None
    new = f"{base}_P", f"{base}_N"
    return new if pairs(*new) else None


def advice(p: str, n: str) -> str:
    new = rename(p, n)
    return (f"rename them {new[0]} and {new[1]}" if new else
            "give both the same name up to a last _P or _N")
