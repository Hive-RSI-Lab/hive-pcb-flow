#!/usr/bin/env python
"""order_quote.py - JLCPCB quote matrix + lead times (SPEC P10).

Builds the qty x surface-finish x mask-colour x assembly matrix the ordering
agent presents at human checkpoint 5, from the board's real geometry (area and
layer count come from the board file, not from a guess) and the transcribed
price points in reference/jlc_pricing.yaml.

HONESTY CONTRACT: every figure here is an ESTIMATE and is labelled as one.
JLC's authoritative price depends on panelisation, promotions, region and
shipping; only the instant-quote page (or the credentialed API) can produce a
real number. The report always carries `estimated: true` and the deep link to
the authoritative quote page, so the human checkpoint compares against reality
instead of trusting this table.

A board with castellated pads (lib/castellation.py) gets the per-order
castellated-holes adder from jlc_pricing.yaml in every row's pcb cost
(`pcb.castellated`) and `spec.castellated_pads`; a board without them shows
neither key. Assembled, it is priced as Standard PCBA, the only service that
builds it, and `spec.pcba` says so; under 70 mm a side it says a panel with
rails and fiducials is needed. Quote that panel with --boards-per-panel: --qty
stays panels, `unit_cost` is per board.

A board with placed parts on both sides is priced as Standard PCBA too
(`spec.both_sides`, `spec.pcba`), with a setup fee and a stencil for each side:
JLC's Economic PCBA solders one side only. A bottom part parts.json doesn't
have placed (dnp, hand_install) leaves the board one-sided.

So is a board with a placed part JLC fits only as Standard PCBA
(`spec.standard_only_parts`, its LCSC codes), by the answer the board keeps:
parts.json's `pcba`, or its stock report (stocklib.standard_only).

Vias under JLC's free size add the via-size option the order will need
(`pcb.via_tier`, `spec.via_tier`). --via-fill none,epoxy prices POFV as a
separate row; on a layer count the fab has stopped selling it on, the price
comes with a `via_fill_stopped` warning in `findings`. --measured-pcb
replaces the table's PCB line with a figure read
from the cart, labelled as such (`pcb.measured`). With --assembly and --parts,
`components` is the parts at parts.json's price breaks, respecting each part's
minimum order, and it is in `total` and `unit_cost`; a line with no refdes is
counted by its LCSC code on the board.

--target N (the brief's cost per board, in the price table's currency) compares
the cheapest row at each quantity with it: `cost_target.by_quantity` gives each
unit cost, its split, what it leaves out (`assembly`, `parts`) and the unpriced
lines.
A quantity over the target is a finding:
  cost_over_target   warning: PCB, assembly and parts per board cost more than
                     the target. The status stays pass: this is an estimate,
                     and the person may take the board anyway.

CLI:
  order_quote.py --pcb board.kicad_pcb [--qty 5,10,30] [--assembly]
                 [--parts parts.json] [--finish HASL,ENIG] [--colors green,black]
                 [--pricing jlc_pricing.yaml] [--out quote.json]
                 [--boards-per-panel N] [--via-fill none,epoxy]
                 [--measured-pcb USD] [--target N]
Exit 0 ok / 2 error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import yaml  # noqa: E402

import castellation  # noqa: E402
import check_mounting  # noqa: E402
import fabmaterial  # noqa: E402
import geom  # noqa: E402
import ledgerlib  # noqa: E402
import safelib  # noqa: E402
import stocklib  # noqa: E402

PRICING = SCRIPTS.parent / "reference" / "jlc_pricing.yaml"


def load_pricing(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "pcb" not in data:
        raise ValueError(f"{path} is not a pricing table")
    return data


def via_fill_stopped(pricing: dict, layers: int,
                     material: str = fabmaterial.FR4) -> str | None:
    """What to tell whoever wants epoxy-filled, capped vias (POFV) on a board
    of this many layers while the fab has stopped selling them (options.
    via_fill_epoxy_stopped: layers, seen, says), else None. A stop is a dated
    sighting of the order page, so callers warn with it and never refuse.
    Where the page has its other capped fill off too (no_capped_vias), the way
    out it names is another fab, not that fill."""
    stop = (pricing.get("options") or {}).get("via_fill_epoxy_stopped") or {}
    if material != fabmaterial.FR4 \
            or layers not in {int(n) for n in stop.get("layers") or []}:
        return None
    none = stop.get("no_capped_vias") or {}
    if layers in {int(n) for n in none.get("layers") or []}:
        also = (f"On {none['seen']} it had its other filled and capped option "
                "greyed out for them too. ")
        out = f"or have another fab make the board. {none['instead']}"
    else:
        also = ""
        out = ("or price 'Copper paste Filled & Capped' on the page, which "
               "costs far more.")
    return (f"JLC doesn't sell epoxy-filled vias on {layers}-layer boards "
            f"right now. Its order page said on {stop['seen']}: "
            f"\"{stop['says']}\" {also}Look at the page again before you act on "
            "this. While it is off, move the vias out of the pads "
            f"(check_wicking lists them), {out}")


def board_via_fill_stopped(pcb: Path) -> str | None:
    """via_fill_stopped for a board file, by JLC's own table; None for a board
    another fab builds (gate.dfm_vendor: the one `vendor choose` recorded,
    else its stackup's)."""
    import gate  # noqa: PLC0415 - gate is big, and only this asks it
    if gate.dfm_vendor(Path(pcb).resolve())[0]:
        return None
    return via_fill_stopped(load_pricing(PRICING),
                            len(geom.load_board(pcb).stackup.copper_layers),
                            fabmaterial.board_family(pcb))


def board_size(pcb: Path) -> tuple[float, float, float]:
    """(width_mm, height_mm, area_dm2) from the board outline."""
    bg = geom.load_board(pcb)
    outline = bg.outline          # geom exposes this as an attribute
    if outline is None or outline.is_empty:
        raise ValueError(f"{pcb.name} has no board outline (Edge.Cuts)")
    x0, y0, x1, y1 = outline.bounds
    w, h = x1 - x0, y1 - y0
    return w, h, (w * h) / 10000.0


def _nearest_qty_price(table: dict, qty: int) -> tuple[float, int]:
    """Price at the closest listed quantity >= qty (else the largest listed),
    scaled linearly when qty exceeds every listed break."""
    breaks = sorted(int(k) for k in table)
    for b in breaks:
        if qty <= b:
            return float(table[b]), b
    top = breaks[-1]
    return float(table[top]) * qty / top, top


AREA_UNIT_MM2 = {"mm2": 1.0, "cm2": 100.0, "dm2": 10000.0, "in2": 645.16}


def area_cost(pricing: dict, layers: int, qty: int, w: float,
              h: float) -> dict:
    """A per-area price (pricing.model per_area, docs/vendors.md): rate per
    unit of board area for one set of `copies` boards (or per board with
    per: board), plus a per-order setup, never under min_price."""
    rate = pricing.get("rate") or {}
    r = rate.get(layers, rate.get(str(layers)))
    if r is None:
        raise ValueError(f"no per-area rate for {layers}-layer boards")
    unit = pricing.get("unit", "in2")
    if unit not in AREA_UNIT_MM2:
        raise ValueError(f"unknown area unit {unit!r}")
    area = w * h / AREA_UNIT_MM2[unit]
    copies = max(1, int(pricing.get("copies", 1)))
    multiples = -(-qty // copies)
    # per: set (default) - the rate buys one set of `copies` boards (OSH
    # Park); per: board - each board pays it, sold in sets of `copies`
    # (Aisler)
    per_board = pricing.get("per", "set") == "board"
    boards = float(r) * area * multiples * (copies if per_board else 1)
    setup = float(pricing.get("setup", 0.0))
    total = max(boards + setup, float(pricing.get("min_price", 0.0)))
    return {"base": round(boards, 2), "base_at_qty": multiples * copies,
            "setup": round(setup, 2), "area": round(area, 3),
            "area_unit": unit, "oversize": 0.0, "options": 0.0,
            "total": round(total, 2)}


def via_tier(bg) -> str | None:
    """The via-size option this board's smallest paid via forces, as JLC's
    hole size; None when every via is at the free size. dfm_check.JLC_VIA_TIER
    is the rule: under 0.2 costs more, and 0.2/0.25 under 0.45 diameter."""
    from dfm_check import JLC_VIA_TIER
    t_drill, t_small, t_dia = JLC_VIA_TIER
    tier = None
    for v in bg.vias_of():
        if not v.drill or v.drill <= 0:
            continue
        dr = round(v.drill, 3)
        if dr < t_drill:
            name = "0.15" if dr >= 0.15 else "0.1"
        elif dr <= t_small and round(v.diameter, 3) < t_dia:
            name = "0.2" if dr < t_small else "0.25"
        else:
            continue
        tier = name if tier is None else min(tier, name, key=float)
    return tier


def pcb_cost(pricing: dict, layers: int, qty: int, w: float, h: float,
             finish: str, color: str, thickness: float = 1.6,
             castellated: bool = False, material: str = "fr4",
             tier: str | None = None, via_fill: str = "none",
             measured: float | None = None) -> dict:
    if pricing.get("model") == "per_area":
        return area_cost(pricing, layers, qty, w, h)
    pcb = pricing["pcb"]
    if material and material != fabmaterial.FR4:
        # a Rogers/PTFE board is JLC's high-frequency product: its own
        # price line, never the FR-4 promo table
        hf = (pcb.get("high_frequency") or {}).get(material) or {}
        base_table = hf.get(layers) or hf.get(str(layers))
        if base_table is None:
            raise ValueError(f"no price points for {layers}-layer "
                             f"{material} boards (jlc_pricing.yaml "
                             "pcb.high_frequency)")
    else:
        base_table = pcb["base"].get(layers) or pcb["base"].get(str(layers))
    if base_table is None:
        raise ValueError(f"no price points for {layers}-layer boards")
    base, at_qty = _nearest_qty_price(base_table, qty)

    promo = float(pcb.get("promo_max_mm", 100))
    oversize = 0.0
    if w > promo or h > promo:
        # The base table is the price of the whole order at promo size, so a
        # bigger board scales it by area (no per-board, per-dm^2 adder: that
        # priced a 4L 120x100 at qty 100 near 15x the table's own point).
        oversize = base * max(0.0, (w * h) / (promo * promo) - 1.0)

    opts = pricing.get("options", {})
    adders = (float(opts.get("surface_finish", {}).get(finish, 0.0))
              + float(opts.get("solder_mask_color", {}).get(color, 0.0))
              + float(opts.get("thickness_mm", {}).get(thickness, 0.0)))
    # the per-order castellated-holes option, only for a board that has them
    cast = float(opts.get("castellated_holes", 0.0)) if castellated else 0.0
    # a via tier the table has no price for is an order option all the same
    tier_usd = float((opts.get("via_tier") or {}).get(tier, 0.0)) if tier else 0.0
    fill = 0.0
    if via_fill != "none":
        table = opts.get("via_fill_epoxy") or {}
        got = table.get(layers, table.get(str(layers)))
        if got is None:
            stopped = via_fill_stopped(pricing, layers, material)
            raise ValueError(f"no POFV price for {layers}-layer boards"
                             + (f". {stopped}" if stopped else ""))
        fill = float(got)
    total = base + oversize + adders + cast + tier_usd + fill
    out = {"base": round(base, 2), "base_at_qty": at_qty,
           "oversize": round(oversize, 2), "options": round(adders, 2),
           "total": round(total, 2)}
    if castellated:
        out["castellated"] = round(cast, 2)
    if tier:
        out["via_tier"] = round(tier_usd, 2)
    if via_fill != "none":
        out["via_fill"] = round(fill, 2)
    if measured is not None:
        # the cart's own figure for this board and these options; only POFV,
        # priced as its own row, stays on top
        out["measured"] = round(measured, 2)
        out["total"] = round(measured + fill, 2)
    return out


def _at_most(table: list, n: int) -> float:
    """The value of the first [limit, value] row n fits under (else the last)."""
    for limit, value in table:
        if n <= limit:
            return float(value)
    return float(table[-1][1])


def standard_assembly_cost(pricing: dict, panels: int, n_parts: int,
                           n_joints: int, n_distinct: int, n_xray: int,
                           boards_per_panel: int, area_cm2: float,
                           both_sides: bool = False) -> dict:
    """Standard PCBA for `panels` panels. n_* are per panel, except n_distinct."""
    a = pricing.get("assembly_standard")
    if not a:
        raise ValueError("pricing has no assembly_standard table")
    pieces = panels * boards_per_panel
    joints = max(float(a["per_joint"]) * n_joints,
                 float(a["min_assembly_per_panel"])) * panels
    feeders = float(a["per_part_feeder"]) * n_distinct
    fixture = float(a["fixture_fee"]) * _at_most(a["fixtures"], pieces)
    packing = (float(a["packing_base"])
               + float(a["packing_per_cm2"]) * area_cm2 * panels)
    n_x = n_xray * panels
    xray = _at_most(a["xray"], n_x) * n_x if n_x else 0.0
    side = "_both_sides" if both_sides else ""
    setup, stencil = float(a["setup_fee" + side]), float(a["stencil" + side])
    return {"service": "standard", "setup": round(setup, 2),
            "stencil": round(stencil, 2), "feeders": round(feeders, 2),
            "joints": round(joints, 2), "fixture": round(fixture, 2),
            "packing": round(packing, 2), "xray": round(xray, 2),
            "n_parts": n_parts, "n_joints": n_joints,
            "n_distinct_parts": n_distinct, "n_xray": n_xray,
            "total": round(setup + stencil + feeders + joints + fixture
                           + packing + xray, 2)}


def _assembled_refs(ent: dict) -> list:
    """The refs of a parts.json line JLC places (bom_cpl's classes: per-ref
    `refdes_class` over line `assembly_class`)."""
    per_ref = ent.get("refdes_class") or {}
    default = ent.get("assembly_class", PLACED)
    return [r for r in ent.get("refdes") or []
            if per_ref.get(r, default) in ASSEMBLED]


def _line_assembled(ent: dict) -> bool:
    """False for a line with nothing to place, such as a board_feature jumper
    or a dnp footprint: it needs no feeder and no parts bought."""
    if ent.get("refdes"):
        return bool(_assembled_refs(ent))
    return ent.get("assembly_class", PLACED) in ASSEMBLED


def _board_pieces(bg) -> dict[str, int]:
    """{LCSC code: pieces on one board} from the code each footprint carries.
    `LCSC` is the schematic's pick; `LCSC Part` came with the library part, so
    a green LED drawn from the red one's footprint has the red one's code
    there. A panel's copies (<ref>_B<n>) are one board's part."""
    seen: dict[str, str] = {}
    for ref, fp in bg.footprints.items():
        if NOT_PLACED & set(fp["attrs"]):
            continue
        props = fp.get("props") or {}
        code = str(props.get("LCSC") or props.get("LCSC Part") or "").strip()
        if code:
            seen[PANEL_REF.sub("", ref)] = code
    return dict(Counter(seen.values()))


def components_cost(parts_json: Path, boards: int, bg=None) -> dict:
    """The placed parts for `boards` boards at parts.json's price breaks, each
    bought in at least its minimum order. A line with no refdes is counted by
    its LCSC code on the board `bg`. `unpriced` lists what the total leaves
    out: a line with no price or no count, a code only the board has."""
    data = json.loads(Path(parts_json).read_text(encoding="utf-8"))
    items = data.get("parts", data) if isinstance(data, dict) else data
    total, unpriced = 0.0, []
    on_board = _board_pieces(bg) if bg is not None else {}
    listed = {str(e.get("lcsc")) for e in items if isinstance(e, dict)}
    for ent in items if isinstance(items, list) else []:
        if not isinstance(ent, dict) or not _line_assembled(ent):
            continue
        each = (len(_assembled_refs(ent)) if ent.get("refdes")
                else on_board.get(str(ent.get("lcsc"))))
        if each is None:
            unpriced.append(ent.get("lcsc") or ent.get("mpn") or "?")
            continue
        need = each * boards
        if not need:
            continue
        buy = max(need, int(ent.get("min_qty") or 1))
        breaks = sorted(ent.get("price_breaks") or [], key=lambda b: b["qty"])
        price = ent.get("price")
        for b in breaks:
            if buy >= b["qty"]:
                price = b["price"]
        if price is None:
            unpriced.append(ent.get("lcsc") or str(ent.get("refdes")))
            continue
        total += float(price) * buy
    unpriced += sorted(set(on_board) - listed)
    out = {"total": round(total, 2), "boards": boards}
    if unpriced:
        out["unpriced"] = unpriced
    return out


def assembly_cost(pricing: dict, qty: int, n_parts: int, n_joints: int,
                  n_extended: int, stencil: bool = True) -> dict:
    a = pricing.get("assembly", {})
    setup = float(a.get("setup_fee", 0.0))
    feeders = float(a.get("per_extended_part_feeder", 0.0)) * n_extended
    joints = float(a.get("per_joint", 0.0)) * n_joints * qty
    sten = float(a.get("stencil", 0.0)) if stencil else 0.0
    total = setup + feeders + joints + sten
    return {"setup": round(setup, 2), "feeders": round(feeders, 2),
            "joints": round(joints, 2), "stencil": round(sten, 2),
            "n_parts": n_parts, "n_joints": n_joints,
            "n_extended_parts": n_extended, "total": round(total, 2)}


PLACED = "smt_placed"
PANEL_REF = re.compile(r"_B\d+$")
ASSEMBLED = (PLACED, "tht")   # bom_cpl.ASSEMBLED_CLASSES: in the upload
NOT_PLACED = {"dnp", "board_only", "exclude_from_pos_files"}   # KiCad attrs


LEADLESS = re.compile(r"QFN|DFN|BGA|LGA|SON", re.I)


def _xray_parts(bg, placed) -> int:
    """Leadless packages among the placed refs, which Standard PCBA X-rays."""
    return sum(1 for ref in placed
               if LEADLESS.search(bg.footprints[ref].get("lib") or ""))


def _placed_refs(parts_json: Path | None) -> set[str] | None:
    """Refs parts.json lists, when it lists them: a footprint in no entry
    (copper feature, artwork, a test point) is not placed. None without refs,
    so an older parts.json counts as before."""
    if parts_json is None or not Path(parts_json).exists():
        return None
    data = json.loads(Path(parts_json).read_text(encoding="utf-8"))
    items = data.get("parts", data) if isinstance(data, dict) else data
    refs: set[str] = set()
    for ent in items if isinstance(items, list) else []:
        if not isinstance(ent, dict):
            continue
        if not ent.get("refdes"):
            return None
        refs.update(str(r) for r in ent["refdes"])
    return refs or None


def _unplaced_refs(parts_json: Path | None) -> set[str]:
    """Refs parts.json declares as NOT machine-placed (bom_cpl's assembly
    classes: line `assembly_class`, per-ref `refdes_class`). JLC places,
    and charges joints for, only smt_placed and tht parts."""
    if parts_json is None or not Path(parts_json).exists():
        return set()
    data = json.loads(Path(parts_json).read_text(encoding="utf-8"))
    items = data.get("parts", data) if isinstance(data, dict) else data
    out: set[str] = set()
    for ent in items if isinstance(items, list) else []:
        if not isinstance(ent, dict):
            continue
        per_ref = ent.get("refdes_class") or {}
        for ref in ent.get("refdes") or []:
            if per_ref.get(ref, ent.get("assembly_class", PLACED)) \
                    not in ASSEMBLED:
                out.add(str(ref))
    return out


def _placed_joints(bg, parts_json: Path | None) -> dict[str, int]:
    """{ref: joints} of the parts the assembler places."""
    unplaced = _unplaced_refs(parts_json)
    listed = _placed_refs(parts_json)
    refs: dict[str, int] = {}
    for pad in bg.pads_of():
        if pad.net is None or pad.ref in unplaced:
            continue
        # a panel's copies are <ref>_B<n>; parts.json has the single board's
        if listed is not None and PANEL_REF.sub("", pad.ref) not in listed:
            continue
        refs[pad.ref] = refs.get(pad.ref, 0) + 1
    return refs


def _both_sides(bg, parts_json: Path | None) -> bool:
    """Whether the assembler places parts on both sides of the board. With no
    refs in parts.json the footprint's own attributes say what isn't placed
    (a test point or logo on the back doesn't make a board two-sided)."""
    placed = set(_placed_joints(bg, parts_json))
    unplaced = _unplaced_refs(parts_json)
    if _placed_refs(parts_json) is None:
        placed = {r for r in placed
                  if not NOT_PLACED & set(bg.footprints[r]["attrs"])}
    return len({p["side"] for p in bg.placements if p["ref"] in placed
                and PANEL_REF.sub("", p["ref"]) not in unplaced}) == 2


def _standard_only(pcb: Path, parts_json: Path | None, bg) -> list[str]:
    """The LCSC codes among the placed parts that JLC fits only as Standard
    PCBA. A code only the board has counts too: components_cost names it."""
    codes = stocklib.standard_only(parts_json, ledgerlib.workspace_of(pcb))
    if not codes:
        return []
    lines = stocklib.parts_lines(parts_json)
    listed = {str(e.get("lcsc")) for e in lines}
    placed = {str(e.get("lcsc")) for e in lines if _line_assembled(e)}
    return sorted(codes & (placed | (set(_board_pieces(bg)) - listed)))


def _assembly_counts(pcb: Path,
                     parts_json: Path | None) -> tuple[int, int, int, str]:
    """(n_parts, n_joints, n_extended, n_extended_source) from the board's
    real pads + parts.json.

    JLC's feeder fee is charged per UNIQUE Extended part (jlc_pricing.yaml
    assembly.note), so n_extended counts DISTINCT parts, never refs. The
    pipeline's parts.json (S6) is the per-distinct-part shape: one entry per
    part with a `basic` flag and NO refs/ref key - the old ref-based mapping
    produced n_extended == 0 on every pipeline board (13 of 24 Extended on
    pd-trigger priced at $0)."""
    bg = geom.load_board(pcb)
    refs = _placed_joints(bg, parts_json)
    n_parts = len(refs)
    n_joints = sum(refs.values())
    n_extended = 0
    source = "no_parts_json"
    if parts_json is not None and Path(parts_json).exists():
        data = json.loads(Path(parts_json).read_text(encoding="utf-8"))
        items = data.get("parts", data) if isinstance(data, dict) else data
        flagged = (isinstance(items, list)
                   and any(isinstance(e, dict) and ("basic" in e or "type" in e)
                           for e in items))
        if flagged:
            # entry-level counting: one dict entry == one distinct part in
            # both list shapes (per-distinct S6, or per-ref entries carrying
            # a basic flag); de-dupe by lcsc in case a part repeats
            seen: set = set()
            n_extended = 0
            for i, ent in enumerate(items):
                if not isinstance(ent, dict):
                    continue
                key = ent.get("lcsc") or ent.get("LCSC") or f"#idx{i}"
                if key in seen:
                    continue
                seen.add(key)
                if not _line_assembled(ent):
                    continue    # dnp / board_feature / hand_install: no feeder
                if not ent.get("basic", ent.get("type", "") == "Basic"):
                    n_extended += 1
            source = "per_distinct_entries"
        else:
            # fallback for shapes without any basic/type flag: count unique
            # parts (by lcsc) and treat unflagged parts as Extended - the
            # conservative (higher-fee) direction for an estimate
            import bom_cpl
            pmap = bom_cpl.load_parts_map(Path(parts_json))
            n_extended = len({(v.get("lcsc") or r)
                              for r, v in pmap.items()})
            source = "per_ref_lcsc_fallback_unflagged_as_extended"
    return n_parts, n_joints, n_extended, source


def _distinct_placed(parts_json: Path | None) -> int:
    """Distinct placed parts: Standard PCBA loads a feeder for each one."""
    if parts_json is None or not Path(parts_json).exists():
        raise ValueError("Standard PCBA (a castellated board) needs --parts: "
                         "its feeder fee is per distinct part")
    data = json.loads(Path(parts_json).read_text(encoding="utf-8"))
    items = data.get("parts", data) if isinstance(data, dict) else data
    return len({(e.get("lcsc") or f"#{i}") for i, e in enumerate(items)
                if isinstance(e, dict)
                and e.get("assembly_class", PLACED) in ASSEMBLED})


def _offered(asked: list[str], allowed) -> list[str]:
    """The asked options the line offers (case-blind); none of them offered
    -> every option the line has. No list -> the asked ones, unchecked."""
    allowed = [str(a) for a in allowed or []]
    if not allowed:
        return asked
    low = {a.lower() for a in allowed}
    return [x for x in asked if x.lower() in low] or allowed


def judge_target(matrix: list[dict], target: float,
                 currency: str) -> tuple[dict, list[dict]]:
    """(cost_target, findings): the cheapest row at each quantity against the
    brief's cost per board."""
    rows, findings = [], []
    best: dict[int, dict] = {}
    for r in matrix:
        n = r.get("boards", r["qty"])
        if n not in best or r["total"] < best[n]["total"]:
            best[n] = r
    for n, r in sorted(best.items()):
        parts = r.get("components")
        unpriced = (parts or {}).get("unpriced") or []
        out = [k for k, v in (("assembly", r.get("assembly")),
                              ("parts", parts)) if v is None]
        over = r["total"] / n > target
        split = {"pcb": r["pcb"]["total"],
                 **({"assembly": r["assembly"]["total"]}
                    if r.get("assembly") else {}),
                 **({"parts": parts["total"]} if parts else {})}
        split = {k: round(v / n, 2) for k, v in split.items()}
        line = {"boards": n, "unit_cost": r["unit_cost"], "over": over,
                "per_board": split}
        if out:
            line["leaves_out"] = out
        if unpriced:
            line["unpriced"] = unpriced
        rows.append(line)
        if not over:
            continue
        msg = (f"{n} boards cost about {r['unit_cost']:.2f} {currency} each ("
               + ", ".join(f"{k} {v:.2f}" for k, v in split.items())
               + f"), over the {target:.2f} target")
        if out or unpriced:
            n_un = len(unpriced)
            gaps = out + ([f"{n_un} unpriced part line{'s' * (n_un > 1)}"]
                          if n_un else [])
            msg += "; the real cost is higher still, without " + " or ".join(gaps)
        findings.append({"kind": "cost_over_target", "severity": "warning",
                         "boards": n, "unit_cost": r["unit_cost"],
                         "target": target, "per_board": split, "msg": msg})
    return {"per_board": target, "by_quantity": rows}, findings


def run(pcb: Path, qtys: list[int], finishes: list[str], colors: list[str],
        assembly: bool = False, parts_json: Path | None = None,
        pricing_path: Path | None = None, thickness: float | None = None,
        vendor: str | None = None, boards_per_panel: int = 1,
        via_fills: list[str] | None = None,
        measured_pcb: float | None = None,
        target: float | None = None) -> dict:
    if target is not None and not target > 0:
        raise ValueError(f"--target {target}: a cost per board is over 0")
    meta_v: dict = {}
    lead_v: dict = {}
    if vendor and not pricing_path:
        import vendors
        prof = vendors.load(vendor)
        meta_v = prof["meta"]
        lead_v = prof.get("lead_time_days") or {}
        src_v = ("reference/" + Path(prof["pricing_file"]).name
                 if prof.get("pricing_file")
                 else f"reference/vendors/{vendor}.yaml")
        pricing = prof["pricing"]
        if pricing.get("model") == "quote_only":
            return quote_only(pcb, prof)
        # only what the vendor offers: OSH Park is purple ENIG, so the CLI's
        # green/HASL default would quote a board they don't make (#700)
        board_v = prof.get("board") or {}
        finishes = _offered(finishes, board_v.get("surface_finish"))
        colors = _offered(colors, board_v.get("solder_mask_colors"))
        if pricing.get("model") == "per_area":
            # one area rate covers every finish/colour the vendor offers
            finishes, colors = finishes[:1], colors[:1]
            if assembly and not pricing.get("assembly"):
                raise ValueError(f"{meta_v.get('name', vendor)} publishes no "
                                 "assembly prices: quote it at "
                                 f"{meta_v.get('quote_url')}")
    else:
        pricing = load_pricing(pricing_path or PRICING)
    w, h, area_dm2 = board_size(pcb)
    bg = geom.load_board(pcb)
    layers = len(bg.stackup.copper_layers)
    n_cast = len(castellation.pads(bg))
    n_fingers = sum(len(p) for _, p in check_mounting.edge_finger_sets(bg))
    tier = via_tier(bg)
    via_fills = via_fills or ["none"]
    # Standard PCBA prices are JLC's: another vendor's table has no such row
    both_sides = bool(assembly) and _both_sides(bg, parts_json)
    std_only = _standard_only(pcb, parts_json, bg) if assembly else []
    standard = bool(assembly and (n_cast or both_sides or std_only)
                    and pricing.get("assembly_standard"))
    # the board's laminate decides the product line and the options it
    # has: a RO4350B board is ENIG + green only, at JLC's HF prices
    material = fabmaterial.board_family(pcb)
    why = fabmaterial.not_offered(material)
    if why:
        raise ValueError(f"board laminate {material}: {why}")
    if material != fabmaterial.FR4 and meta_v \
            and meta_v.get("id") not in (None, "jlcpcb"):
        # the HF rows, options and price line are JLC's; another vendor's
        # FR-4 table would quietly price a Rogers board as FR-4
        raise ValueError(f"board laminate {material}: only JLC's "
                         "high-frequency line is encoded; quote it at "
                         f"{meta_v.get('quote_url') or meta_v.get('id')}")
    if material != fabmaterial.FR4:
        mrow = fabmaterial.row(material)
        allowed_f = [str(f) for f in mrow.get("surface_finish") or []]
        allowed_c = [str(c) for c in mrow.get("solder_mask_colors") or []]
        finishes = _offered(finishes, allowed_f)
        colors = _offered(colors, allowed_c)
    if thickness is None:
        # FR-4 keeps its 1.6 mm default; an HF board's thickness is its
        # stackup's finished one (board_init wrote it into (general))
        thickness = (round(float(bg.stackup.total_thickness), 3)
                     if material != fabmaterial.FR4 else 1.6)

    n_parts, n_joints, n_extended = (0, 0, 0)
    n_extended_source = None
    if assembly:
        n_parts, n_joints, n_extended, n_extended_source = \
            _assembly_counts(pcb, parts_json)

    n_distinct, n_xray = 0, 0
    if standard:
        placed = _placed_joints(bg, parts_json)
        n_xray = _xray_parts(bg, placed)
        if n_cast or (parts_json is not None and Path(parts_json).exists()):
            n_distinct = _distinct_placed(parts_json)
        else:
            # no parts list: a footprint and value is a part
            n_distinct = len({(bg.footprints[r]["lib"],
                               bg.footprints[r]["value"])
                              for r in placed})

    matrix = []
    for qty in qtys:
        for finish in finishes:
            for color in colors:
                for fill in via_fills:
                    pc = pcb_cost(pricing, layers, qty, w, h, finish, color,
                                  thickness, castellated=n_cast > 0,
                                  material=material, tier=tier, via_fill=fill,
                                  measured=measured_pcb)
                    row = {"qty": qty, "surface_finish": finish,
                           "solder_mask_color": color, "pcb": pc,
                           "total": pc["total"]}
                    if fill != "none":
                        row["via_fill"] = fill
                    if assembly:
                        ac = (standard_assembly_cost(
                                pricing, qty, n_parts, n_joints, n_distinct,
                                n_xray, boards_per_panel, w * h / 100.0,
                                both_sides=both_sides)
                              if standard else
                              assembly_cost(pricing, qty, n_parts, n_joints,
                                            n_extended))
                        row["assembly"] = ac
                        row["total"] = round(pc["total"] + ac["total"], 2)
                        if parts_json is not None and (
                                standard or Path(parts_json).exists()):
                            comp = components_cost(parts_json,
                                                   qty * boards_per_panel, bg)
                            row["components"] = comp
                            row["total"] = round(row["total"] + comp["total"],
                                                 2)
                    if boards_per_panel > 1:
                        row["boards"] = qty * boards_per_panel
                    row["unit_cost"] = round(
                        row["total"] / (qty * boards_per_panel), 2)
                    matrix.append(row)
    matrix.sort(key=lambda r: (r["qty"], r["total"]))

    lt = pricing.get("lead_time_days") or lead_v
    pcb_lt = (lt.get("pcb", {}).get(layers)
              or lt.get("pcb", {}).get(str(layers)) or {})
    if material != fabmaterial.FR4:
        pcb_lt = lt.get("pcb", {}).get("high_frequency") or pcb_lt
    lead = {"pcb_days": pcb_lt,
            "assembly_additional_days": lt.get("assembly_additional")
            if assembly else 0,
            "note": lt.get("note")}

    # measured estimate-vs-API bias (jlc_pricing.yaml meta.measured_vs_api):
    # surfaces the KNOWN underestimate magnitude in the artifact the human
    # reads at H5, instead of leaving it as prose in SKILL/LEARNINGS
    src = src_v if meta_v else "reference/jlc_pricing.yaml"
    disclaimer = (f"Estimates from {src} - NOT a quote. "
                  "Confirm at the authoritative quote URL before ordering.")
    calibration = None
    mva = pricing.get("meta", {}).get("measured_vs_api")
    if isinstance(mva, list):
        ratios = []
        for pt in mva:
            if not isinstance(pt, dict):
                continue
            est, api = pt.get("estimate_pcb"), pt.get("api_price")
            if est and api:
                ratios.append(float(api) / float(est))
        if ratios:
            lo, hi = min(ratios), max(ratios)
            calibration = {
                "observed_underestimate":
                    f"{lo:.1f}-{hi:.1f}x low vs live API calculate (measured)",
                "points": mva,
            }
            disclaimer += (f" Measured live API prices ran {lo:.1f}-{hi:.1f}x "
                           "HIGHER than this table - treat these figures as "
                           "a LOWER BOUND.")

    spec = {"layers": layers, "width_mm": round(w, 2),
            "height_mm": round(h, 2), "area_dm2": round(area_dm2, 4),
            "thickness_mm": thickness, "assembly": assembly,
            "n_parts": n_parts, "n_joints": n_joints,
            "n_extended_parts": n_extended}
    if n_cast:
        # only on a castellated board, so every other spec stays as it was
        spec["castellated_pads"] = n_cast
    if both_sides:
        # only when it is, for the same reason
        spec["both_sides"] = True
    if standard and std_only:
        spec["standard_only_parts"] = std_only
    if standard or (assembly and n_cast):
        spec["pcba"] = castellation.needs_standard_pcba(w, h)
    if n_fingers:
        # the pricing table has no row for it, so say so beside the count
        spec["gold_fingers"] = n_fingers
        spec["gold_fingers_note"] = ("gold fingers and their bevel are not in "
                                     "this estimate: read the price on the "
                                     "vendor's quote page")
    if tier:
        spec["via_tier"] = tier
    if boards_per_panel > 1:
        spec["boards_per_panel"] = boards_per_panel
    if measured_pcb is not None:
        spec["pcb_measured"] = True
    if material != fabmaterial.FR4:
        # only off FR-4, for the same reason: order_submit binds it
        spec["material"] = material
    if assembly:
        # only in assembly runs, so the P10 bench spec stays byte-identical
        spec["n_extended_source"] = n_extended_source

    payload = {
        "script": "order_quote",
        "status": "pass",
        "board": pcb.name,
        "estimated": True,
        "disclaimer": disclaimer,
        "authoritative_quote_url":
            pricing.get("meta", {}).get("authoritative_quote_url")
            or meta_v.get("quote_url"),
        "pricing_verified": pricing.get("meta", {}).get("verified")
        or pricing.get("verified") or meta_v.get("verified"),
        "currency": pricing.get("meta", {}).get("currency")
        or pricing.get("currency", "USD"),
        "spec": spec,
        "lead_time": lead,
        "matrix": matrix,
        "cheapest": matrix[0] if matrix else None,
    }
    if target is not None:
        payload["cost_target"], payload["findings"] = judge_target(
            matrix, target, payload["currency"])
    stopped = (via_fill_stopped(pricing, layers, material)
               if "epoxy" in via_fills else None)
    if stopped:
        payload.setdefault("findings", []).append(
            {"kind": "via_fill_stopped", "severity": "warning",
             "layers": layers, "msg": stopped})
    if calibration is not None:
        payload["calibration"] = calibration
    if meta_v:
        payload["vendor"] = meta_v.get("id")
    return payload


def quote_only(pcb: Path, prof: dict) -> dict:
    """A vendor that publishes no prices: the board's spec and where to get
    the real number, no estimate at all."""
    w, h, area_dm2 = board_size(pcb)
    layers = len(geom.load_board(pcb).stackup.copper_layers)
    meta = prof["meta"]
    return {"script": "order_quote", "status": "quote_only",
            "board": pcb.name, "vendor": meta["id"], "estimated": False,
            "disclaimer": f"{meta.get('name')} publishes no price table: get "
                          "the price from its quote page.",
            "authoritative_quote_url": meta.get("quote_url"),
            "spec": {"layers": layers, "width_mm": round(w, 2),
                     "height_mm": round(h, 2),
                     "area_dm2": round(area_dm2, 4)},
            "matrix": [], "cheapest": None}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--qty", default="5,10,30",
                    help="comma list of quantities (default 5,10,30)")
    ap.add_argument("--finish", default="HASL,ENIG")
    ap.add_argument("--colors", default="green")
    ap.add_argument("--thickness", type=float, default=None,
                    help="board thickness, mm (default 1.6 on FR-4; the "
                         "board's own on a high-frequency laminate)")
    ap.add_argument("--assembly", action="store_true",
                    help="include SMT assembly in the matrix")
    ap.add_argument("--parts", help="parts.json (Basic/Extended feeder fees)")
    ap.add_argument("--pricing", help="override reference/jlc_pricing.yaml")
    ap.add_argument("--vendor", help="price at this vendor "
                    "(reference/vendors/<id>.yaml; default JLC)")
    ap.add_argument("--boards-per-panel", type=int, default=1,
                    help="--pcb is a panel of N boards: --qty is panels, "
                         "unit_cost is per board")
    ap.add_argument("--via-fill", default="none",
                    help="comma list of none,epoxy: POFV as a row of its own")
    ap.add_argument("--measured-pcb", type=float,
                    help="the cart's PCB price for this order, replacing the "
                         "table's")
    ap.add_argument("--target", type=float,
                    help="the brief's cost per board: warn at each quantity "
                         "that costs more (cost_over_target)")
    ap.add_argument("--out", help="write JSON here instead of stdout")
    args = ap.parse_args(argv)

    try:
        rep = run(Path(args.pcb),
                  [int(q) for q in args.qty.split(",") if q.strip()],
                  [f.strip() for f in args.finish.split(",") if f.strip()],
                  [c.strip() for c in args.colors.split(",") if c.strip()],
                  assembly=args.assembly,
                  parts_json=Path(args.parts) if args.parts else None,
                  pricing_path=Path(args.pricing) if args.pricing else None,
                  thickness=args.thickness, vendor=args.vendor,
                  boards_per_panel=args.boards_per_panel,
                  via_fills=[f.strip() for f in args.via_fill.split(",")
                             if f.strip()],
                  measured_pcb=args.measured_pcb, target=args.target)
    except Exception as exc:  # noqa: BLE001
        err = {"script": "order_quote", "status": "error",
               "error": f"{type(exc).__name__}: {exc}"}
        text = json.dumps(err, indent=1)
        (safelib.atomic_write_text(Path(args.out), text) if args.out
         else print(text))
        return 2

    text = json.dumps(rep, indent=1)
    (safelib.atomic_write_text(Path(args.out), text) if args.out
     else print(text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
