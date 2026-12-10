"""check_pdn.py - power-distribution decoupling inventory (SPEC 6.3, P8).

One concern: does each power rail have the reservoir it needs? For every rail in
constraints.json["power"], gather the caps associated with it (the same
decoupling.json metadata check_decoupling uses) and sanity-check the inventory:
 - the caps the board puts straight across the rail and ground join the
   recorded ones: decoupling.json records a cap against an IC pin, so a bulk
   cap at the rail's source or connector, with no IC pin beside it, is on the
   board and not in the file (a rail with no IC on it has none recorded at
   all). Those it adds are listed as `caps_from_board`; a footprint KiCad
   marks `dnp` ships empty and is not one;
 - a rail with NO decoupling at all is an error (nothing holds the rail up
   during a transient);
 - a rail with caps but NO bulk reservoir (nothing >= 1 uF) is a warning (only
   ceramics -> poor low-frequency impedance / droop under load steps);
 - a cap's value comes from its association, else from the board's footprint
   (decoupling.json need not carry one). A cap with neither readable is
   pdn_value_unread (warning): "no bulk" can't be said of a rail while any of
   its caps is unread, so that rail gets this finding instead.

Ceramic (high-frequency) coverage is REPORTED but not gated: an input/bulk rail
legitimately carries only bulk capacitance, and flagging it would false-positive
on real supplies (the corpus +5V / VBUS rails are exactly this). Plane-connection
width is left to check_current (pour neckdown) - the same geometry, one owner.

A power entry marked "switch_node" is skipped: a switch node carries no
decoupling. A rail with no cap and no IC on it still errors, and the message
names the way out for a net listed only for its current budget: "pdn": false.

A ground/return net in the power list (there for its current budget) is
skipped: caps decouple a rail TO it, so it cannot itself be undecoupled.

The corpus rails all carry bulk + caps, so this check is clean on all goldens.

CLI: --pcb board.kicad_pcb --constraints constraints.json --decoupling dec.json
     [--out report.json]                       exit 0/1/2 per SPEC section 6.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import checklib  # noqa: E402
import geom  # noqa: E402
from checklib import violation  # noqa: E402
import check_decoupling  # noqa: E402  (reuse the farad parser)
from check_ratings import is_ground  # noqa: E402  (one ground-name rule)

SCRIPT = "check_pdn"
BULK_MIN_F = 1e-6              # a bulk reservoir cap is >= 1 uF
CERAMIC_MAX_F = 1e-6          # high-frequency ceramic decoupling is < 1 uF
NO_IC_HINT = ("; no IC sits on it, so if it is in power[] only for its "
              "current budget (a fused input node, a connector stub) mark "
              "the entry \"pdn\": false")


def rail_caps(rail: str, assocs: list[dict]) -> list[dict]:
    return [a for a in assocs if a.get("rail") == rail]


def board_caps(bg: geom.BoardGeom, rail: str) -> list[dict]:
    """Caps the board itself puts straight across `rail` and a ground net, in
    the association shape. decoupling.json only records caps placed against an
    IC pin, so a rail's bulk cap beside its connector or regulator output (or
    every cap of a rail with no IC on it: a header feeding an LED) is on the
    board and not in the file. A `dnp` footprint ships empty and is skipped."""
    out = []
    # a geometry without footprints (a test stub of nets only) has none
    for ref, fp in sorted((getattr(bg, "footprints", None) or {}).items()):
        if not re.match(r"^C\d+$", ref) or "dnp" in (fp.get("attrs") or ()):
            continue
        nets = {p.net for p in bg.pads_of(ref=ref) if p.net}
        if len(nets) != 2 or rail not in nets:
            continue
        other = (nets - {rail}).pop()
        if not is_ground(other):
            continue
        out.append({"cap": ref, "rail": rail, "value": fp.get("value"),
                    "source": "board"})
    return out


def rail_ics(bg: geom.BoardGeom, rail: str) -> list[str]:
    """The ICs (U/IC refs) with a pad on `rail`. A net in power[] with none
    (a fused input node, a connector stub) is there for its current budget,
    not because anything draws from it; a geometry stub without pads has
    none to name."""
    pads_of = getattr(bg, "pads_of", None)
    if pads_of is None:
        return []
    return sorted({p.ref for p in pads_of(net=rail)
                   if p.ref and re.match(r"^(U|IC)\d+$", p.ref)})


def cap_farads(bg: geom.BoardGeom, assoc: dict) -> float | None:
    """The association's value, else the board's own for that footprint."""
    return check_decoupling.parse_farads(
        check_decoupling.association_value(bg, assoc))


def check_rail(bg: geom.BoardGeom, rail: str, current_a, assocs: list[dict]):
    caps = rail_caps(rail, assocs)
    recorded = {a.get("cap") for a in caps}
    from_board = [c for c in board_caps(bg, rail) if c["cap"] not in recorded]
    caps = caps + from_board
    parsed = [(a.get("cap"), cap_farads(bg, a)) for a in caps]
    refs = sorted({c for c, _ in parsed if c})
    unread = sorted({c for c, f in parsed if c and f is None})
    bulk = [c for c, f in parsed if f is not None and f >= BULK_MIN_F]
    ceramic = [c for c, f in parsed if f is not None and f < CERAMIC_MAX_F]
    total_f = sum(f for _, f in parsed if f is not None)
    on_board = rail in bg.nets

    violations: list[dict] = []
    ics = rail_ics(bg, rail) if not caps else []
    if not caps:
        violations.append(violation(
            SCRIPT, "error", None, None, rail, [],
            f"power rail {rail}"
            f"{f' ({current_a} A)' if current_a is not None else ''} has no "
            f"decoupling capacitors"
            f"{'' if ics or not hasattr(bg, 'pads_of') else NO_IC_HINT}",
            SCRIPT, kind="pdn_undecoupled", rail=rail, cap_count=0,
            ics=ics))
    elif unread and not bulk:
        violations.append(violation(
            SCRIPT, "warning", None, None, rail, unread,
            f"power rail {rail}: no readable value on {', '.join(unread)}, so "
            "its reservoir can't be judged: give them a value on the "
            "footprint or in decoupling.json", SCRIPT,
            kind="pdn_value_unread", rail=rail, cap_count=len(caps)))
    elif not bulk:
        violations.append(violation(
            SCRIPT, "warning", None, None, rail, refs,
            f"power rail {rail} has {len(caps)} cap(s) but no bulk reservoir "
            f"(>= 1 uF); only ceramics hold it", SCRIPT, kind="pdn_no_bulk",
            rail=rail, cap_count=len(caps), bulk_count=0))

    facts = {"rail": rail, "current_a": current_a, "on_board": on_board,
             "caps": refs, "caps_from_board": sorted(c["cap"] for c in from_board),
             "cap_count": len(caps), "bulk_count": len(bulk),
             "ceramic_count": len(ceramic), "caps_unread": unread,
             "total_uf": checklib.rnd(total_f * 1e6)}
    return violations, facts


def run(argv=None):
    ap = argparse.ArgumentParser(
        description="PDN decoupling inventory per power rail.")
    ap.add_argument("--pcb", required=True, help="path to .kicad_pcb")
    ap.add_argument("--constraints", required=True,
                    help="constraints.json with a power list")
    ap.add_argument("--decoupling", required=True,
                    help="decoupling.json (cap<->rail associations)")
    ap.add_argument("--out", help="write JSON report here instead of stdout")
    args = ap.parse_args(argv)

    cons = checklib.load_json(args.constraints, "constraints")
    meta = checklib.load_json(args.decoupling, "decoupling metadata")
    assocs = meta.get("associations", [])
    bg = geom.load_board(Path(args.pcb))

    violations: list[dict] = []
    checked: list[dict] = []
    for entry in cons.get("power", []):
        rail = entry.get("net")
        if not rail:
            continue
        # `"pdn": false` opts a power entry out of the decoupling inventory:
        # nets declared only so rules_gen sizes their trace width (e.g. the
        # raw-input stub BEFORE a reverse-polarity element) are not rails
        # anything decouples by design (S14 finding).
        if entry.get("pdn") is False:
            checked.append({"rail": rail, "current_a": entry.get("current_a"),
                            "skipped": "pdn:false (width-only power entry)"})
            continue
        # A return net listed under `power` only so rules_gen sizes it for the
        # return current is not a rail: decoupling is measured TO it, never on
        # it (scorecard 2026-09-29: bb-buck, sbuck-5v3a and bldc-motor-driver
        # each waived this same GND finding).
        # A buck's switch node carries no decoupling by design: a cap on it
        # shorts the switch every cycle (#1576; check_current, rules_gen and
        # stitch_vias read the same key).
        if entry.get("switch_node"):
            checked.append({"rail": rail, "current_a": entry.get("current_a"),
                            "skipped": "switch_node: never decoupled"})
            continue
        if is_ground(rail):
            checked.append({"rail": rail, "current_a": entry.get("current_a"),
                            "skipped": "return net: decoupled to, not on"})
            continue
        vs, facts = check_rail(bg, rail, entry.get("current_a"), assocs)
        violations.extend(vs)
        checked.append(facts)

    judged = [c for c in checked if "skipped" not in c]
    payload = checklib.report(
        SCRIPT, args.pcb, violations, checked=checked,
        nothing_to_judge=None if judged else
        "constraints list no power rail to judge")
    return payload, args.out


def main(argv=None) -> int:
    return checklib.cli_wrap(SCRIPT, lambda: run(argv))


if __name__ == "__main__":
    raise SystemExit(main())
