"""What a chip does from power-on until something writes its registers, held
against the board it sits on, for check_straps.py (#1659).

pd_straps    a USB-PD controller that picks its dead-battery mode and its
             I2C address from two divider pins (TPS25750 / TPS25751 ADCIN1
             and ADCIN2). Each divider is decoded to its number, the pair is
             looked up in the datasheet's table, and the mode is compared
             with what the board has: an EEPROM on the controller's own bus,
             a charger on it, a host on the target bus. Kinds pd_strap_unlisted
             (a pair the table doesn't list, or a pin with no divider) and
             pd_strap_mode (a mode the datasheet gives for another topology).
sense_reset  a charger whose current limits are worked out from a sense
             resistor value held in a register: from power-on until firmware
             writes that register the chip assumes its default. A fitted
             resistor of another value scales every limit by default / fitted.
             Kind sense_default.

The tables are reference/reset_states.yaml's `pd_straps` and `sense_reset`,
each row cited to the datasheet's page. A pin this can't work out (another
part on the divider, no value on a resistor) is named in the facts as
not_judged, never guessed.
"""
import re

import checklib
import engcalc

SCRIPT = "check_straps"
SOURCE = SCRIPT
NOT_FITTED = re.compile(r"\b(DNP|DNF|DNI|DO NOT (POPULATE|FIT)|NOT FITTED)\b",
                        re.I)
IC = re.compile(r"^(U|IC|M|MOD|A|MCU|MK|CPU)\d", re.I)
PLUG = re.compile(r"^(J|P|CN|CON|X)\d", re.I)
QUIET = re.compile(r"^(C|TP|H|MH)\d", re.I)      # no DC path
FILTER_OHM = 100      # a series part this small only filters or damps a line
SENSE_MAX_OHM = 0.2   # above this a resistor there is no current sense
SENSE_TOL = 0.10      # 10 mOhm and 9.1 mOhm are the same setting


def compile_rows(doc: dict) -> None:
    """The regexes of the two tables, compiled in place (load_kb)."""
    for key in ("pd_straps", "sense_reset"):
        for row in doc.get(key) or []:
            row["_match"] = re.compile(row["match"], re.I)
    for row in doc.get("pd_straps") or []:
        for k in ("eeproms", "chargers"):
            row["_" + k] = re.compile(row[k], re.I)


def names_of(board, ref: str) -> tuple[str, str]:
    lib = (board.comps.get(ref) or {}).get("lib_id") or ""
    return board.value(ref), lib.split(":")[-1]


def row_of(board, ref: str, rows: list) -> dict | None:
    if not IC.match(ref):
        return None
    names = names_of(board, ref)
    return next((r for r in rows if any(r["_match"].search(n)
                                        for n in names)), None)


def pin_of(board, ref: str, name: str) -> str | None:
    return next((p for p, m in sorted(board.pins[ref].items())
                 if m["name"] == name.upper()), None)


def fitted(board, bg, ref: str) -> bool:
    attrs = ((bg.footprints.get(ref) or {}).get("attrs") or ()
             if bg is not None else ())
    return "dnp" not in attrs and not NOT_FITTED.search(board.value(ref))


def far_side(board, ref: str, pin: str) -> str:
    return board.net(ref, next(q for q in board.pins[ref] if q != pin))


def resistor(board, ref: str) -> bool:
    return bool(re.match(r"^R\d", ref, re.I)) and len(board.pins[ref]) == 2


def divider(board, bg, ref: str, pin: str, row: dict):
    """(ratio of the strap's reference the pin sits at, None) or (None, why).
    ratio is "open" for a pin with nothing on it. 1.5 V on the pin is the
    table's own tie to the chip's 1.5 V output."""
    g = board.net(ref, pin)
    tops = {n: p for n in ("LDO_3V3", "LDO_1V5")
            if (p := pin_of(board, ref, n))}
    top = board.net(ref, tops["LDO_3V3"]) if "LDO_3V3" in tops else None
    if top is None:
        return None, "the netlist names no LDO_3V3 pin on it"
    if g == top:
        return 1.0, None
    if "LDO_1V5" in tops and g == board.net(ref, tops["LDO_1V5"]):
        return float(row["mid_ratio"]), None
    if board.rail(g) == 0:
        return 0.0, None
    up = down = 0.0
    for r, q in board.nodes.get(g, []):
        if (r, q) == (ref, pin) or QUIET.match(r) \
                or not fitted(board, bg, r):
            continue
        if not resistor(board, r):
            return None, f"{r}.{q} ({board.value(r)}) is on its net"
        ohm = engcalc.parse_value(board.value(r))
        if not ohm:
            return None, (f"{r} has no value this can read "
                          f"({board.value(r)!r})")
        far = far_side(board, r, q)
        if far == g:
            continue
        if far == top:
            up += 1 / ohm
        elif board.rail(far) == 0:
            down += 1 / ohm
        else:
            return None, (f"{r} goes to {board.label(far)}, which is neither "
                          "the chip's LDO_3V3 nor ground")
    if not up and not down:
        return "open", None
    return up / (up + down), None


def on_bus(board, bg, ref: str, pins: list) -> list[str]:
    """The fitted ICs and connectors on the nets of `ref`'s pins named in
    `pins`, seen through series resistors of FILTER_OHM or less."""
    found = set()
    for name in pins:
        pin = pin_of(board, ref, name)
        if pin is None:
            continue
        todo = [board.net(ref, pin)]
        seen = set(todo)
        while todo:
            g = todo.pop()
            if board.rail(g) is not None:
                continue
            for r, q in board.nodes.get(g, []):
                if r == ref or not fitted(board, bg, r):
                    continue
                if IC.match(r) or PLUG.match(r):
                    found.add(r)
                elif resistor(board, r):
                    ohm = engcalc.parse_value(board.value(r))
                    far = far_side(board, r, q)
                    if ohm is not None and ohm <= FILTER_OHM \
                            and far not in seen:
                        seen.add(far)
                        todo.append(far)
    return sorted(found)


def is_a(board, ref: str, rx) -> bool:
    return any(rx.search(n) for n in names_of(board, ref))


def listed(board, refs: list) -> str:
    return " and ".join(f"{r} ({board.value(r)})" for r in refs)


def mode_faults(board, ref, row, mode, eeprom, charger, host) -> list[str]:
    """Why the datasheet gives `mode` for another board than this one."""
    out = []
    says = row["modes"][mode]
    if mode == "NegotiateHighVoltage":
        if eeprom:
            out.append(f"{listed(board, eeprom)} on its own bus loads its "
                       "configuration, and the datasheet says this mode "
                       "can't be used with an EEPROM")
        if charger and says.get("no_charger"):
            out.append(f"it also runs {listed(board, charger)}, and the "
                       "datasheet says this mode isn't valid with a battery "
                       "charger")
    elif mode == "AlwaysEnableSink" and not host:
        if charger and says.get("host_runs_charger"):
            out.append("the datasheet gives this mode for a board whose "
                       "external controller runs the charger, but nothing is "
                       f"on its target bus and it runs "
                       f"{listed(board, charger)} itself")
        elif eeprom:
            out.append("it turns its sink path on before "
                       f"{listed(board, eeprom)} has loaded its "
                       "configuration, and the datasheet recommends SafeMode "
                       "with an EEPROM")
    elif mode == "SafeMode" and not eeprom and not host:
        out.append("in this mode the sink path stays off until a "
                   "configuration is loaded, and nothing on the board can "
                   "load one: no EEPROM on its own bus and no host on its "
                   "target bus")
    return out


def check_pd_straps(board, kb, bg, pad_pos) -> tuple[list, list]:
    viols, facts = [], []
    for ref in sorted(board.pins):
        row = row_of(board, ref, kb.get("pd_straps") or [])
        if row is None:
            continue
        pins = [pin_of(board, ref, n) for n in row["pins"]]
        fact = {"ref": ref, "part": board.value(ref),
                "name": " and ".join(row["pins"])}
        facts.append(fact)
        if None in pins:
            fact["not_judged"] = "the netlist doesn't name both pins"
            continue
        ratios, codes, opens = [], [], []
        for name, pin in zip(row["pins"], pins):
            ratio, why = divider(board, bg, ref, pin, row)
            if why:
                fact["not_judged"] = f"{name}: {why}"
                break
            ratios.append(ratio)
            if ratio == "open":
                opens.append(name)
            else:
                codes.append(next(i for i, top in enumerate(row["bands"])
                                  if ratio <= top))
        if "not_judged" in fact:
            continue
        nets = [board.pins[ref][p]["net"] for p in pins]
        fact["ratios"] = [r if r == "open" else round(r, 4) for r in ratios]
        if opens:
            viols.append(checklib.violation(
                SCRIPT, "warning", pad_pos(bg, ref, pins[0]), None, nets[0],
                [ref], f"{ref} ({board.value(ref)}): nothing sets "
                f"{' or '.join(opens)}, so the mode and the I2C address it "
                "starts with aren't defined. Tie each pin to ground, "
                "LDO_1V5 or LDO_3V3, or fit a divider from LDO_3V3",
                SOURCE, kind="pd_strap_unlisted", open=opens))
            continue
        fact["codes"] = codes
        mode = next((m for m, spec in row["modes"].items()
                     if codes in spec["pairs"]), None)
        read = (f"{row['pins'][0]} reads {codes[0]} and {row['pins'][1]} "
                f"reads {codes[1]}")
        if mode is None:
            pairs = "; ".join(
                f"{m} " + " ".join(f"{a},{b}" for a, b in spec["pairs"])
                for m, spec in row["modes"].items())
            viols.append(checklib.violation(
                SCRIPT, "warning", pad_pos(bg, ref, pins[0]), None, nets[0],
                [ref], f"{ref} ({board.value(ref)}): {read}, a pair its "
                f"datasheet doesn't list ({pairs}), so the mode it starts in "
                "is not known. Change a divider to a listed pair", SOURCE,
                kind="pd_strap_unlisted", codes=codes))
            continue
        own = on_bus(board, bg, ref, row["controller_bus"])
        eeprom = [r for r in own if is_a(board, r, row["_eeproms"])]
        charger = [r for r in own if is_a(board, r, row["_chargers"])]
        host = [r for r in on_bus(board, bg, ref, row["target_bus"])
                if not is_a(board, r, row["_eeproms"])
                and not is_a(board, r, row["_chargers"])]
        fact.update(mode=mode, eeprom=eeprom, charger=charger, host=host)
        for why in mode_faults(board, ref, row, mode, eeprom, charger, host):
            viols.append(checklib.violation(
                SCRIPT, "warning", pad_pos(bg, ref, pins[0]), None, nets[0],
                [ref] + sorted({*eeprom, *charger}),
                f"{ref} ({board.value(ref)}): {read}, which is {mode}, but "
                f"{why}. Pick the pair for the mode this board needs from "
                f"the datasheet's table ({row['table']})", SOURCE,
                kind="pd_strap_mode", codes=codes, mode=mode))
    return viols, facts


def reach(board, bg, g: str) -> set:
    """Net group g and those behind series parts of FILTER_OHM or less that
    are no current sense themselves (a sense line's own filter)."""
    seen, todo = {g}, [g]
    while todo:
        for r, q in board.nodes.get(todo.pop(), []):
            if not resistor(board, r) or not fitted(board, bg, r):
                continue
            ohm = engcalc.parse_value(board.value(r))
            if ohm is None or not SENSE_MAX_OHM < ohm <= FILTER_OHM:
                continue
            far = far_side(board, r, q)
            if far not in seen:
                seen.add(far)
                todo.append(far)
    return seen


def sense_between(board, bg, ref: str, pair: list):
    """([resistor refs], ohm) across the two sense pins, (.., None) when none
    is found or one's value can't be read."""
    pins = [pin_of(board, ref, n) for n in pair]
    if None in pins:
        return [], None
    a, b = (reach(board, bg, board.net(ref, p)) for p in pins)
    refs, cond = [], 0.0
    if a & b:
        return [], None         # both pins on one net: no resistor to read
    for r in sorted(board.pins):
        if not re.match(r"^RS?\d", r, re.I) or not fitted(board, bg, r):
            continue
        nets = {board.net(r, p) for p in board.pins[r]}
        if not (nets & a and nets & b):
            continue
        ohm = engcalc.parse_value(board.value(r))
        if not ohm:
            return [r], None
        if ohm <= SENSE_MAX_OHM:
            refs.append(r)
            cond += 1 / ohm
    return refs, (1 / cond if cond else None)


def check_sense_reset(board, kb, bg, pad_pos) -> tuple[list, list]:
    viols, facts = [], []
    for ref in sorted(board.pins):
        row = row_of(board, ref, kb.get("sense_reset") or [])
        if row is None:
            continue
        for sense in row["senses"]:
            fact = {"ref": ref, "part": board.value(ref),
                    "name": "/".join(sense["pins"])}
            facts.append(fact)
            refs, ohm = sense_between(board, bg, ref, sense["pins"])
            if ohm is None:
                fact["not_judged"] = (
                    f"{refs[0]} has no value this can read "
                    f"({board.value(refs[0])!r})" if refs else
                    f"no sense resistor found between {fact['name']}")
                continue
            fitted_m, default_m = ohm * 1000, float(row["default_mohm"])
            fact.update(resistors=refs, mohm=round(fitted_m, 2),
                        default_mohm=default_m)
            if abs(fitted_m / default_m - 1) <= SENSE_TOL:
                continue
            scale = default_m / fitted_m
            other = [float(v) for v in row["settings_mohm"]
                     if abs(fitted_m / float(v) - 1) <= SENSE_TOL]
            cure = (f"Have the firmware write {sense['bit']} before anything "
                    "else and say so in a waiver, or fit "
                    f"{default_m:g} mOhm" if other else
                    f"The register only offers "
                    f"{' or '.join(f'{v:g}' for v in row['settings_mohm'])} "
                    f"mOhm: fit {default_m:g} mOhm")
            viols.append(checklib.violation(
                SCRIPT, "warning", pad_pos(bg, refs[0], "1"), None,
                board.pins[ref][pin_of(board, ref, sense["pins"][0])]["net"],
                [ref] + refs,
                f"{ref} ({board.value(ref)}) takes its {sense['what']} "
                f"current from {' and '.join(refs)}, {fitted_m:.3g} mOhm, but "
                f"from power-on it assumes {default_m:g} mOhm until "
                f"{sense['bit']} is written, so its {sense['what']} current "
                f"limits act at {scale:.2g} times what the registers say. "
                f"{cure}", SOURCE, kind="sense_default",
                fitted_mohm=round(fitted_m, 2), default_mohm=default_m))
    return viols, facts
