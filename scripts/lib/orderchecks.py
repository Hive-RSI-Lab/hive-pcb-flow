"""orderchecks.py - what an order must carry that only the design knows:
the stackup and impedance setting its controlled nets were sized for, and
enough Extended parts in the account's parts inventory (order_submit, #1613).

Impedance. A board's controlled nets are the ones the toolchain already gives
an impedance: constraints.json `diff_pairs`, high_speed pairs found by name,
`rf` nets and high_speed entries with an `impedance_ohm`
(route_critical.diff_specs / rf_specs). Their widths were solved on the
stackup architecture/stackup.md chose, so an order with impedance control off,
or on another stackup, builds other impedances. JLC sells impedance control on
FR-4 boards of 4 layers and up; on a 2-layer or high-frequency board there is
nothing to order and the widths alone hold the target.

Parts inventory. JLC's Open API has no parts-inventory call here, so the stock
comes from a file the person exports or types: CSV (LCSC number and stock
columns) or JSON ({"C123": 40}, or a list of objects). Nothing here goes
online.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
from pathlib import Path

_SCRIPTS = str(Path(__file__).resolve().parent.parent)
if _SCRIPTS not in sys.path:  # for route_critical, bom_cpl, stock_check
    sys.path.insert(0, _SCRIPTS)

REMARK_PREFIX = "Stackup: "
MIN_LAYERS = 4          # JLC's impedance option starts at 4 layers
# how every line this module writes for the person starts; order_submit drops
# them from an earlier order.json before writing today's
STEP_PREFIXES = ("IMPEDANCE CONTROL:", "IMPEDANCE:", "IMPEDANCE UNKNOWN:",
                 "STACKUP MISMATCH:", "STACKUP UNKNOWN:", "EXTENDED PARTS:",
                 "EXTENDED NOT IN INVENTORY:", "INVENTORY NOT READ:",
                 "INVENTORY NOT CHECKED:", "PART CLASS UNKNOWN:")
_NAMED = 4              # nets or refs spelled out in a message

_LCSC_HEADS = ("lcsc", "lcscpart", "lcscpartnumber", "lcscpartno",
               "jlcpcbpart", "jlcpcbpartnumber", "jlcpcbpartno", "jlcpart")
# the count free to use comes before a total
_STOCK_HEADS = ("available", "availableqty", "availablequantity",
                "availablestock", "stock", "stockqty", "stockquantity",
                "instock", "qty", "quantity")


class InventoryError(ValueError):
    """An inventory file, BOM or parts.json that can't be read for the check."""


def _some(items: list[str]) -> str:
    more = len(items) - _NAMED
    return ", ".join(items[:_NAMED]) + (f" and {more} more" if more > 0 else "")


# --------------------------------------------------------------- impedance

def stackups() -> dict:
    """reference/stackups.yaml's entries, {} when it can't be read."""
    try:
        import yaml
        doc = yaml.safe_load(
            (Path(__file__).resolve().parents[2] / "reference"
             / "stackups.yaml").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - reported as "no known stackup"
        return {}
    return (doc or {}).get("stackups") or {}


def _ids_in(text: str, known: dict) -> list[str]:
    """Stackup ids in the text, in order: those reference/stackups.yaml lists
    (the longest wins where one starts another, JLC2313_1.6 / _1.6_2oz) and
    whatever else is shaped like a JLC id, so an unlisted one isn't passed
    over for the next one the file compares it with."""
    pats = [re.escape(k) for k in sorted(known, key=len, reverse=True)]
    listed = r"(?<![\w-])(?:" + "|".join(pats) + r")(?![\w-])|" if pats else ""
    found = re.findall(listed + r"\bJLC[\w-]*\d[\w-]*", text)
    return list(dict.fromkeys(found))


def chosen_stackup(ws: Path, known: dict) -> tuple[str | None, str]:
    """(id, where it was read, or why it can't be) from architecture/
    stackup.md: the first id in the `Chosen` heading's section, else on a line
    starting with "Chosen", else the only stackup the file names."""
    path = Path(ws) / "architecture" / "stackup.md"
    if not path.is_file():
        return None, "there is no architecture/stackup.md"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    window: list[str] = []
    for i, line in enumerate(lines):
        if line.lstrip().startswith("#") and "chosen" in line.lower():
            window = [line]
            for nxt in lines[i + 1:i + 21]:
                if nxt.lstrip().startswith("#"):
                    break
                window.append(nxt)
            break
    line = next((x for x in lines if re.match(r"\W*chosen\b", x, re.I)
                 and _ids_in(x, known)), "")
    for text, where in (("\n".join(window), "its Chosen section"),
                        (line, "its Chosen line")):
        ids = _ids_in(text, known)
        if ids:
            break
    else:
        ids, where = _ids_in("\n".join(lines), known), "the one stackup it names"
        if len(ids) > 1:
            return None, ("architecture/stackup.md names " + _some(ids)
                          + " and doesn't say which is Chosen")
    if not ids:
        return None, ("architecture/stackup.md names no stackup of "
                      "reference/stackups.yaml")
    if ids[0] not in known:
        return None, (f"architecture/stackup.md chose {ids[0]}, which "
                      "reference/stackups.yaml doesn't list")
    return ids[0], f"architecture/stackup.md, {where}"


def _constraints_path(pcb: Path, ws: Path) -> Path | None:
    import checklib
    found = checklib.find_constraints(pcb)
    if found is not None:
        return found
    path = Path(ws) / "architecture" / "constraints.json"
    return path if path.is_file() else None


def controlled_nets(constraints: dict) -> list[str]:
    """One label per controlled pair or net: "USB_DP/USB_DN 90 ohm"."""
    import route_critical
    pairs = route_critical.diff_specs(constraints, set())
    out = [f"{s['p'].lstrip('/')}/{s['n'].lstrip('/')} {float(s['impedance_ohm']):g} ohm"
           for s in pairs]
    halves = {net for s in pairs for net in (s["p"], s["n"])}
    out += [f"{s['net']} {float(s['impedance_ohm']):g} ohm"
            for s in route_critical.rf_specs(constraints, halves)]
    return out


def _inner_oz(entry: dict) -> float | None:
    """The stackup's inner copper weight, None without inner layers or when
    they differ (one order field covers them all)."""
    oz = {float(ly.get("copper_oz", 1.0)) for ly in
          [x for x in entry.get("stack") or []
           if x.get("type") == "copper"][1:-1]}
    return oz.pop() if len(oz) == 1 else None


def impedance_need(pcb: Path, ws: Path, material_row: dict,
                   quote_layers: int | None) -> dict:
    """What the order must say about impedance:

    {nets, stackup, source, layers, inner_oz, order, problems, unread}
    `order` is True when impedance control must be bought on `stackup`.
    `problems` are errors; `unread` says why the Chosen stackup can't be read
    on a board that needs one (the caller decides: an API order can't go out
    on it, a person at the quote page can still pick it)."""
    need = {"nets": [], "stackup": None, "source": "", "layers": quote_layers,
            "inner_oz": None, "order": False, "problems": [], "unread": None}
    path = _constraints_path(Path(pcb), ws)
    if path is None:
        need["source"] = "no constraints.json: impedance nets not checked"
        return need
    try:
        nets = controlled_nets(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        need["problems"].append(
            f"IMPEDANCE UNKNOWN: {path.name} can't be read for controlled-"
            f"impedance nets ({type(exc).__name__}: {exc}) - fix it, then "
            "re-run order_submit")
        return need
    need["nets"] = nets
    if not nets:
        return need
    known = stackups()
    sid, need["source"] = chosen_stackup(ws, known)
    entry = known.get(sid) or {}
    need["stackup"] = sid
    layers = entry.get("layers")
    if sid and quote_layers and int(quote_layers) != int(layers):
        need["problems"].append(
            f"STACKUP MISMATCH: {_some(nets)} were sized on {sid} "
            f"({layers} layers, {need['source']}) but the quote is for "
            f"{quote_layers} layers - re-run order_quote on this board, or "
            "correct the Chosen stackup")
    if entry.get("vendor"):
        need["problems"].append(
            f"STACKUP MISMATCH: {_some(nets)} were sized on {sid}, a "
            f"{entry['vendor']} stackup, and this is a JLCPCB order - order "
            "there, or choose a JLC stackup and size the widths on it")
    need["layers"] = layers or quote_layers
    if int(need["layers"] or 0) < MIN_LAYERS \
            or material_row.get("impedance_control") is False:
        return need
    if sid is None:
        need["unread"] = (
            f"STACKUP UNKNOWN: {_some(nets)} need impedance control, but "
            f"{need['source']} - name the stackup under a Chosen heading")
        return need
    need["inner_oz"] = _inner_oz(entry)
    need["order"] = True
    return need


def quote_mismatches(need: dict | None, param: dict) -> list[str]:
    """How a pcbParam differs from what the board's controlled nets need."""
    if not (need or {}).get("order"):
        return []
    out = []
    flag = param.get("impedanceFlag")
    if str(flag).lower() != "yes":
        out.append(f"impedanceFlag is {flag!r} but {_some(need['nets'])} need "
                   "impedance control")
    named = [p[len(REMARK_PREFIX):]
             for p in str(param.get("orderDetailsRemark") or "").split("; ")
             if p.startswith(REMARK_PREFIX)]
    if named != [need["stackup"]]:
        out.append(f"the remark names stackup {', '.join(named) or 'none'}, "
                   f"the Chosen one is {need['stackup']}")
    if param.get("layer") != need["layers"]:
        out.append(f"layer is {param.get('layer')!r}, {need['stackup']} has "
                   f"{need['layers']}")
    inner = need.get("inner_oz")
    if inner is not None:
        try:
            same = abs(float(param.get("insideCuprumThickness")) - inner) < 0.01
        except (TypeError, ValueError):
            same = False
        if not same:
            out.append(f"insideCuprumThickness is "
                       f"{param.get('insideCuprumThickness')!r}, "
                       f"{need['stackup']} has {inner:g} oz inner copper")
    return out


def impedance_step(need: dict) -> str | None:
    """The line the person follows on the quote page, None without controlled
    nets."""
    if not need["nets"]:
        return None
    if need["unread"]:
        return need["unread"] + ", and pick it on the quote page."
    if need["order"]:
        return (f"IMPEDANCE CONTROL: {_some(need['nets'])} were sized on "
                f"{need['stackup']} - on the quote page set 'Impedance "
                f"Control: Yes', pick stackup {need['stackup']}, and check "
                "the summary names it before paying.")
    return (f"IMPEDANCE: {_some(need['nets'])} have a target impedance, but "
            "JLC sells no impedance control on this board (FR-4 of "
            f"{MIN_LAYERS} layers and up only) - leave the option off; the "
            "routed widths alone hold the target.")


# --------------------------------------------------------- parts inventory

def _head(name) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def _pick(heads: list[str], wanted: tuple[str, ...]) -> str | None:
    by = {_head(h): h for h in reversed(heads)}
    return next((by[w] for w in wanted if w in by), None)


def _count(value, where: str) -> int:
    text = str(value if value is not None else "").replace(",", "").strip()
    if not re.fullmatch(r"\d+(\.0+)?", text):
        raise InventoryError(f"{where}: stock {value!r} is not a whole number")
    return int(float(text))


def read_inventory(path: Path) -> dict[str, int]:
    """{LCSC number: stock} from a CSV or JSON file; rows of one number add
    up. A file it can't read raises InventoryError: an unread row would look
    like a part that isn't held."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise InventoryError(f"{path.name}: {exc}") from exc
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise InventoryError(f"{path.name}: {exc}") from exc
        rows = ([{"LCSC": k, "Stock": v} for k, v in data.items()]
                if isinstance(data, dict) else data)
        if not isinstance(rows, list) \
                or not all(isinstance(r, dict) for r in rows):
            raise InventoryError(f"{path.name}: not a {{LCSC: stock}} object "
                                 "or a list of objects")
        heads = list(dict.fromkeys(k for r in rows for k in r))
        if not rows:
            return {}
    else:
        first = text.splitlines()[0] if text.strip() else ""
        reader = csv.DictReader(io.StringIO(text),
                                delimiter=max(",;\t", key=first.count))
        rows, heads = list(reader), list(reader.fieldnames or [])
    code_col, stock_col = _pick(heads, _LCSC_HEADS), _pick(heads, _STOCK_HEADS)
    if code_col is None or stock_col is None:
        raise InventoryError(
            f"{path.name}: needs an LCSC column and a Stock column, has "
            f"{', '.join(map(str, heads)) or 'no header row'}")
    out: dict[str, int] = {}
    for i, row in enumerate(rows, 1):
        code = str(row.get(code_col) or "").strip().upper()
        if not code:
            continue
        out[code] = out.get(code, 0) + _count(
            row.get(stock_col), f"{path.name} row {i} ({code})")
    return out


def parts_file(ws: Path) -> Path:
    """The workspace's parts.json, where the state map puts it."""
    import knowledgelib
    try:
        return knowledgelib._ws_paths(Path(ws))["parts"]
    except (OSError, ValueError, TypeError, AttributeError):
        # a broken state.json is the release check's to report
        return Path(ws) / "parts" / "parts.json"


def extended_parts(bom: Path, parts: Path) -> tuple[list[dict], list[str]]:
    """([{lcsc, mpn, refs, per_board}] of the BOM's Extended parts, one per
    LCSC number; [LCSC numbers parts.json doesn't class])."""
    import bom_cpl
    import stock_check
    try:
        rows = stock_check.read_bom(Path(bom))
        records = bom_cpl.load_parts_records(
            Path(parts) if Path(parts).is_file() else None)
    except (OSError, ValueError, TypeError, KeyError, AttributeError,
            bom_cpl.AssemblyDataError) as exc:
        raise InventoryError(str(exc)) from exc
    known = {r["lcsc"].strip().upper(): r for r in records if r["lcsc"]}
    found: dict[str, dict] = {}
    unclassed: list[str] = []
    for row in rows:
        code = row["LCSC"].upper()
        rec = known.get(code) or {}
        status = rec.get("jlc_status", "unknown")
        if not code or status == "basic":
            continue
        if status != "extended":
            if code not in unclassed:
                unclassed.append(code)
            continue
        part = found.setdefault(code, {"lcsc": code, "mpn": rec.get("mpn"),
                                       "refs": [], "per_board": 0})
        part["refs"] += row["refs"]
        part["per_board"] += len(row["refs"])
    return list(found.values()), unclassed


def inventory_shortfalls(parts: list[dict], stock: dict[str, int],
                         build_qty: int) -> list[str]:
    """One message per Extended part the inventory can't cover."""
    out = []
    for p in parts:
        need = p["per_board"] * int(build_qty)
        have = stock.get(p["lcsc"], 0)
        if have < need:
            mpn = f" ({p['mpn']})" if p.get("mpn") else ""
            out.append(
                f"EXTENDED NOT IN INVENTORY: {p['lcsc']}{mpn} at "
                f"{_some(p['refs'])}: {p['per_board']} per board x "
                f"{build_qty} boards = {need} needed, {have} in the parts "
                f"inventory - buy {need - have} into it before ordering")
    return out


def check_inventory(bom: Path | None, parts: Path, inventory: Path | None,
                    build_qty: int | None, assembled: bool
                    ) -> tuple[list[str], str | None]:
    """(problems, the person's line). With an inventory file the check runs
    and every short part is a problem; without one the Extended parts are only
    listed, since nobody can read the account's stock from here."""
    if bom is None or (inventory is None and not assembled):
        return [], None
    try:
        found, unclassed = extended_parts(bom, parts)
        if inventory is None:
            if not found:
                return [], None
            return [], (
                "EXTENDED PARTS: " + ", ".join(
                    f"{p['lcsc']} x{p['per_board']}" for p in found)
                + " per board. Their stock in your JLC parts inventory was "
                "not checked: if JLC is to assemble them from it, re-run "
                "with --inventory FILE (columns LCSC, Stock).")
        stock = read_inventory(inventory)
    except InventoryError as exc:
        if inventory is None:
            return [], ("EXTENDED PARTS: the BOM's part classes can't be read "
                        f"({exc}), so nothing compared them with your JLC "
                        "parts inventory.")
        return [f"INVENTORY NOT READ: {exc}"], None
    if found and not build_qty:
        return ["INVENTORY NOT CHECKED: the build quantity is unknown - pass "
                "--qty"], None
    note = None
    if unclassed:
        note = ("PART CLASS UNKNOWN: parts.json doesn't say whether "
                f"{_some(unclassed)} are Basic or Extended, so the parts "
                "inventory was not checked for them.")
    return (inventory_shortfalls(found, stock, build_qty or 0), note)
