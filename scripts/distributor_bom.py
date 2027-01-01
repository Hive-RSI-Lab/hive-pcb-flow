#!/usr/bin/env python
"""distributor_bom.py - DigiKey and Mouser BOMs for a self-assembled build.

Owner, 2026-10-01: "equivalent digikey and or mouser boms ... in case the
assembly fee is too high". bom_cpl.py calls write() right after it writes the
BOM of record, so every fab step leaves, beside the JLC pair in fab/:

  <ws>_BOM_digikey.csv  DigiKey myLists / BOM Manager upload
  <ws>_BOM_mouser.csv   Mouser BOM Tool upload
  <ws>_BOM_cost.json    the two totals side by side - only when at least one
                        distributor's API keys are set

<ws> is the board workspace dir name (PCB-0022-A_nfc-card). Rows come from
BOM-full.csv, so hand-installed, off-board, customer-supplied and
select-on-test parts are in too; each row's assembly class is in the Notes
column. `dnp` and `board_feature` lines are left out: nothing is bought for
them. Lines that share an MPN merge into one row, so the distributor does not
split one part's quantity. Quantity = per board x --boards (default 1).

Column headers. DigiKey: its own upload template ("Digi-Key Part Number",
"Manufacturer Name", "Manufacturer Part Number", "Customer Reference",
"Quantity 1"), taken from DigiKey's BOM Manager upload page as shown in a
Georgia Tech capstone handout; today's myLists upload was not checked live.
Mouser: the BOM Tool maps columns by hand at upload (and remembers the map);
its own field names could not be read (mouser.com refuses scripted fetches), so
these are plain names chosen to map on sight. Both are UNCONFIRMED against a
live upload - LEARNINGS 2026-10-01 [bom][fab].

A line with no MPN takes one from the LCSC data the workspace already holds
(parts/parts.json, then parts/<LCSC>.json); the manufacturer comes the same
way. A line still without an MPN stays in the file with the MPN blank, and its
designators are listed in the warnings (bom_cpl prints them on stderr).

Prices: with HWDE_DIGIKEY_CLIENT_ID + _SECRET and/or HWDE_MOUSER_API_KEY set
(or their bare names, in the env or in the secrets folder: lib/distributors.py), each MPN is looked up and the distributor part number,
stock and unit price at the order quantity are filled in. Without keys the
by-MPN files are still written and a warning says prices were not looked up.
Only a hit with the line's own part number is taken; without one the line's
distributor columns stay blank and a warning names the line. So a line whose
"MPN" is only a value ("10k") is never matched: give it its real part number.
Several makers can sell parts under one number (TL431), and their pinouts can
differ. Among hits with our number the one from the line's own manufacturer is
taken. When there is none, the row names the maker whose part it is, and Notes
and a warning say it isn't ours. A line with no manufacturer on record says so
in Notes when more than one maker sells its number: add `brand` to parts.json.
Another maker's part can also stand less under the same number: ProTek's
PSM712-LF-T7 takes a 600 W surge, UMW's 150 W. When the line's `attributes` in
parts.json and Digi-Key's parameters both state a rating in _RATINGS (surge
power and current, voltages, rectified, drain and collector current, power) and
theirs is lower, or their clamp lets more voltage through at no more current,
Notes and a warning say WEAKER with both figures. Of several other makers, one
that isn't weaker is taken first, and of those one with stock that sells as few
as the build needs. Our maker's part is passed over the same way when it only
comes on a reel (MDD's SMAJ5.0A: 5000 for $799) that costs over $10 more than
another maker's: Notes then say what ours would cost. No WEAKER isn't a pass: a rating either side
leaves out, or states for another surge shape or temperature point (the air or
the case at 25 C), is not compared, nor is a transistor's on-resistance.
One number can name two bodies too: Digi-Key's TL431 from EVVO is a leaded
TO-92, the board's a SOT-23. A hit whose mount or package contradicts the
line's footprint (lib/pkgname.py reads both) is passed over. When no other has
the number, the row gets no order number, and Notes and a warning say WRONG
PACKAGE. A package either side leaves unsaid is never held against a hit, and
Mouser's answers don't state one.
When Digi-Key has our part only by the reel or not at all, a parts.json line
can name the part to buy there instead:
  "digikey": {"mpn": "US1M-13-F", "manufacturer": "Diodes Incorporated",
              "why": "MDD's comes in reels of 10000"}
The Digi-Key list then looks up and orders that one, and its Notes say SECOND
PART, whose place it takes and why. `mpn` and `manufacturer` are both needed,
`why` is not. Compare ratings and pinout before you write it. JLC's files and
the Mouser list keep the line's own part.
DigiKey sells one part in several packs (full reel, cut tape), each with its
own order number: the row has the number, price and minimum order of the pack
that costs least at the order quantity. When even that pack's minimum is more
than the build needs, Notes and a warning say so.
A placed line that no distributor looked up holds in stock at the order
quantity is warned with its refs, value and quantity (`no_stock` in the
report and the cost file, #1603): the build would force a substitute, to
review first.
A line the distributor gave no answer for (HTTP 500, or 429 at DigiKey's limit
of 1000 lookups a day) says NOT LOOKED UP in Notes: its blank columns don't
say the distributor lacks the part. At a 429 the lookups stop, and every line
left says so too. Rebuild the list once the limit resets (00:00 UTC).
Missing keys, a failed lookup or a transport error never fail the fab step.
Run again within 6 hours on the same lines, the files stay as they are and
nothing is looked up, and a warning says when they were made; a changed line,
an edited file or a line with no answer looks everything up again, and so does
--refresh-prices. Use that right before an order: stock changes by the hour.
With --no-price-lookup such files stay whatever their age.

CLI (read-only on its input; writes only into --out-dir):
  distributor_bom.py --bom-full fab/BOM-full.csv --out-dir DIR
                     [--ws-name NAME] [--parts-dir parts/] [--boards N]
                     [--no-price-lookup] [--refresh-prices]
                     [--out report.json]
Exit 0 written (warnings on stderr) / 2 error.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS / "lib"))

import distributors  # noqa: E402
import dsresolve  # noqa: E402
import pkgname  # noqa: E402

# a list made from the same lines this recently stays as it is: each rebuild
# would otherwise use one of the key's 1,000 searches a day per line
KEEP_HOURS = 6

DIGIKEY_FIELDS = ["Digi-Key Part Number", "Manufacturer Name",
                  "Manufacturer Part Number", "Customer Reference",
                  "Quantity 1", "Notes", "Description", "LCSC",
                  "Stock", "Unit Price (USD)", "Extended Price (USD)"]
MOUSER_FIELDS = ["Mouser Part Number", "Manufacturer",
                 "Manufacturer Part Number", "Customer Part Number",
                 "Quantity", "Notes", "Description", "LCSC",
                 "Stock", "Unit Price", "Extended Price"]
# BOM-full classes nothing is bought for.
SKIP_CLASSES = ("dnp", "board_feature")
# fitted to the board, so a missing offer forces a substitute part on it;
# off_board and customer_supplied lines are bought or brought otherwise
PLACED_CLASSES = ("smt_placed", "hand_install", "select_on_test")


# ------------------------------------------------------------- input rows
def read_bom_full(path: Path) -> list[dict]:
    with Path(path).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _second_part(lcsc: str, ent) -> dict:
    got = {k: str(ent.get(k) or "").strip() if isinstance(ent, dict) else ""
           for k in ("mpn", "manufacturer", "why")}
    if not (got["mpn"] and got["manufacturer"]):
        raise ValueError(f"parts.json {lcsc}: `digikey` needs both `mpn` and "
                         "`manufacturer`")
    return got


def _attributes(got) -> dict[str, str]:
    """`attributes` as name -> value, from LCSC's [{name, value}] or a dict."""
    if isinstance(got, list):
        got = {a.get("name"): a.get("value") for a in got
               if isinstance(a, dict)}
    if not isinstance(got, dict):
        return {}
    return {str(k): str(v) for k, v in got.items() if k and v}


def lcsc_index(parts_dir: Path | None) -> dict[str, dict]:
    """LCSC number -> {mpn, manufacturer} from the workspace's own part data:
    parts/<LCSC>.json first, parts/parts.json lines over it (the sourced line
    carries JLC's `brand`; an extraction file usually does not). A line's
    `digikey` {mpn, manufacturer, why}, the part to buy there instead, comes
    along, as do its `attributes`; ValueError when it lacks the number or the maker."""
    out: dict[str, dict] = {}
    if parts_dir is None or not Path(parts_dir).is_dir():
        return out

    def put(lcsc, ent):
        lcsc = str(lcsc or "").strip()
        if not lcsc or not isinstance(ent, dict):
            return
        cur = out.setdefault(lcsc, {"mpn": "", "manufacturer": ""})
        mpn = ent.get("mpn") or ent.get("mfr_part") or ""
        man = ent.get("manufacturer") or ent.get("brand") or ""
        if mpn:
            cur["mpn"] = str(mpn)
        if man:
            cur["manufacturer"] = str(man)
        rated = _attributes(ent.get("attributes"))
        if rated:
            cur["attributes"] = rated
        if ent.get("digikey"):
            cur["digikey"] = _second_part(lcsc, ent["digikey"])

    for f in sorted(Path(parts_dir).glob("C*.json")):
        try:
            ent = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        put(ent.get("lcsc") or f.stem if isinstance(ent, dict) else "", ent)
    pj = Path(parts_dir) / "parts.json"
    if pj.is_file():
        try:
            data = json.loads(pj.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
        items = data.get("parts", data) if isinstance(data, dict) else data
        if isinstance(items, list):
            for ent in items:
                if isinstance(ent, dict):
                    put(ent.get("lcsc") or ent.get("LCSC"), ent)
    return out


def _refs(designator: str) -> list[str]:
    return [r.strip() for r in str(designator or "").split(",") if r.strip()]


def build_lines(bom_full: list[dict], lcsc_data: dict[str, dict],
                boards: int = 1) -> list[dict]:
    """BOM-full rows -> one buy line per MPN (a line with no MPN stands alone).

    {mpn, manufacturer, refs[], qty_per_board, qty, classes[], comment,
     footprint, lcsc, mpn_source (bom|lcsc|""), digikey ({} or the part to
     buy there instead), attributes {name: value}}"""
    lines: list[dict] = []
    by_mpn: dict[str, dict] = {}
    for row in bom_full:
        cls = (row.get("Assembly Class") or "").strip()
        if cls in SKIP_CLASSES:
            continue
        lcsc = (row.get("LCSC") or "").strip()
        mpn = (row.get("MPN") or "").strip()
        known = lcsc_data.get(lcsc, {})
        src = "bom" if mpn else ""
        if not mpn and known.get("mpn"):
            mpn, src = known["mpn"], "lcsc"
        refs = _refs(row.get("Designator"))
        try:
            per_board = int(row.get("Qty Per Board") or len(refs) or 1)
        except ValueError:
            per_board = len(refs) or 1
        key = mpn.upper()
        line = by_mpn.get(key) if key else None
        if line is None:
            line = {"mpn": mpn, "manufacturer": known.get("manufacturer", ""),
                    "refs": [], "qty_per_board": 0, "classes": [],
                    "comment": (row.get("Comment") or "").strip(),
                    "footprint": (row.get("Footprint") or "").strip(),
                    "lcsc": lcsc, "mpn_source": src, "digikey": {},
                    "attributes": {}}
            lines.append(line)
            if key:
                by_mpn[key] = line
        line["refs"] += refs
        line["qty_per_board"] += per_board
        if cls and cls not in line["classes"]:
            line["classes"].append(cls)
        line["lcsc"] = line["lcsc"] or lcsc
        line["manufacturer"] = line["manufacturer"] or known.get(
            "manufacturer", "")
        line["digikey"] = line["digikey"] or known.get("digikey", {})
        line["attributes"] = line["attributes"] or known.get("attributes", {})
    for line in lines:
        line["qty"] = line["qty_per_board"] * boards
    return lines


def lines_for(provider: str, lines: list[dict]) -> list[dict]:
    """The lines as `provider` is asked for them: on the Digi-Key list a
    line's second part takes its place, with `instead_of` naming ours."""
    if provider != "digikey":
        return lines
    return [{**ln, "mpn": ln["digikey"]["mpn"],
             "manufacturer": ln["digikey"]["manufacturer"], "mpn_source": "",
             "attributes": {},      # ours, not the second part's
             "instead_of": " ".join(filter(None, (ln["manufacturer"],
                                                  ln["mpn"]))),
             "why": ln["digikey"]["why"]} if ln["digikey"] else ln
            for ln in lines]


# ---------------------------------------------------------------- pricing
def price_at(breaks: list[dict], qty: int) -> tuple[float | None, int]:
    """(unit price, quantity actually bought). The break with the largest
    quantity not above `qty`; below the smallest break, that break's price at
    its own quantity (the minimum order)."""
    good = sorted((int(b["qty"]), float(b["unit_price"])) for b in breaks or []
                  if b.get("qty") is not None and b.get("unit_price") is not None)
    if not good:
        return None, qty
    if qty < good[0][0]:
        return good[0][1], good[0][0]
    unit = good[0][1]
    for q, p in good:
        if q <= qty:
            unit = p
    return unit, qty


# Words in a company name that don't tell one maker from another.
_COMMON_WORDS = frozenset("""
    advanced china co company corp corporation division elec electric
    electronic electronics group guangdong inc incorporated industry
    international limited ltd semicon semiconductor semiconductors shanghai
    shenzhen taiwan tech technologies technology the usa""".split())


# Groups whose divisions sell one catalogue under one set of part numbers, so a
# listing may name either: DigiKey says "Vishay Dale", LCSC "Vishay Intertech".
_GROUPS = frozenset({"vishay"})


def _maker_words(name: str) -> list[str]:
    # accents off: "W\u00fcrth" is LCSC's "Wurth"
    name = "".join(c for c in unicodedata.normalize("NFKD", name.lower())
                   if not unicodedata.combining(c))
    words = re.findall(r"\w+", name)
    if words and words[0] in _GROUPS:
        return words[:1]
    return [w for w in words if w not in _COMMON_WORDS] or words


def same_maker(a: str, b: str, table: list[dict]) -> bool:
    """Whether two listings' maker names are one maker: "SAMSUNG" and "Samsung
    Electro-Mechanics", "UMW(Youtai Semiconductor Co., Ltd.)" and "UMW". The
    datasheet maker table decides when it knows either name; otherwise one
    name must open with the other's words. When unsure it says no, so the
    list flags a part too many, never one too few."""
    ma, mb = (dsresolve.maker_of("", n, table)[0] for n in (a, b))
    if ma or mb:
        return ma is mb
    # "RUILON(Shenzhen Ruilongyuan Elec)": a short name, the full one in brackets
    na, nb = ([w for w in map(_maker_words, re.split(r"[()]", n)) if w]
              for n in (a, b))
    return any(wa[:len(wb)] == wb[:len(wa)] for wa in na for wb in nb)


def _best_pack(hit: dict, qty: int) -> tuple[str, float | None, int]:
    """(order number, unit price, quantity bought) of the pack that costs
    least at `qty`. A Digi-Reel adds a reeling fee its prices leave out, so it
    is taken only when no other pack sells as few as `qty`."""
    offers = []
    for pack in hit.get("packs") or [hit]:
        unit, buy = price_at(pack.get("price_breaks"), qty)
        if unit is not None:
            offers.append((pack.get("distributor_pn") or "", unit, buy,
                           "digi-reel" in str(pack.get("package")).lower()))
    if any(buy <= qty and not reeled for _, _, buy, reeled in offers):
        offers = [o for o in offers if not o[3]]
    if not offers:
        return hit.get("distributor_pn") or "", None, qty
    return min(offers, key=lambda o: o[1] * o[2])[:3]


def _wrong_package(hit: dict, footprint: str) -> str:
    """How the hit's body contradicts the footprint ("the part is through
    hole, the footprint surface mount"), "" when it doesn't or either side
    doesn't say."""
    foot = pkgname.describe(footprint)
    if re.search(r"[-_]TH(?![A-Z])", footprint.upper()):   # EasyEDA CAP-TH_...
        foot["mount"] = "tht"
    params = hit.get("parameters") or {}
    part = pkgname.describe(params.get("Package / Case"))
    if not part["family"]:
        part = pkgname.describe(params.get("Supplier Device Package"))
    said = str(params.get("Mounting Type") or "").lower()
    smd, tht = "surface mount" in said, "through hole" in said
    if smd or tht:       # both: a connector with soldered legs, so no call
        part["mount"] = None if smd and tht else "smd" if smd else "tht"
    return "; ".join(pkgname.compare(part, foot))


_DISSIPATION = ("Pd - Power Dissipation", "Power Dissipation",
                "Total Power Dissipation(Pd)")
# What a part can stand, where more is stronger: (words for it, unit, LCSC's
# attribute names, how Digi-Key's parameter name opens). Names are compared
# without spaces.
_RATINGS = (
    ("surge power", "W", ("Peak Pulse Power Dissipation (Ppp)",),
     "Power - Peak Pulse"),
    ("surge current", "A", ("Peak Pulse Current (Ipp)",),
     "Current - Peak Pulse"),
    ("working voltage", "V", ("Reverse Stand-Off Voltage (Vrwm)",),
     "Voltage - Reverse Standoff"),
    ("reverse voltage", "V", ("Voltage - DC Reverse(Vr)",),
     "Voltage - DC Reverse (Vr)"),
    ("rectified current", "A", ("Current - Rectified",),
     "Current - Average Rectified (Io)"),
    ("drain voltage", "V", ("Drain to Source Voltage",
                            "Drain-Source Voltage"),
     "Drain to Source Voltage (Vdss)"),
    ("rated voltage", "V", ("Voltage Rated", "Voltage Rating"),
     "Voltage - Rated"),
    ("power", "W", ("Power(Watts)",), "Power (Watts)"),
    ("collector voltage", "V", ("Collector - Emitter Voltage VCEO",),
     "Voltage - Collector Emitter Breakdown"),
    ("collector current", "A", ("Current - Collector(Ic)",),
     "Current - Collector (Ic)"),
    ("drain current", "A", ("Current - Continuous Drain(Id)",),
     "Current - Continuous Drain (Id)"),
    ("power", "W", _DISSIPATION, "Power Dissipation (Max)"),
    ("power", "W", _DISSIPATION, "Power - Max"),
)
# Digi-Key marks these (Ta), with the air at 25 C, or (Tc), with the case at
# 25 C. The case figure can be ten times the other. LCSC doesn't say which it
# gives, but no package gets rid of more than about 3 W into the air.
_AT_25C = ("Current - Continuous Drain (Id)", "Power Dissipation (Max)")
_AIR_MAX_W = 3.0
_PREFIX = {"": 1.0, "u": 1e-6, "\u00b5": 1e-6, "\u03bc": 1e-6, "m": 1e-3,
           "k": 1e3}


def _amounts(text: str, unit: str) -> list[float]:
    """Every figure in `unit`: "30A@8/20us\u300134A@8/20us" -> [30, 34],
    "0.0625W, 1/16W" -> [0.0625, 0.0625]. What follows an @ or stands in
    brackets is a condition or the same figure again."""
    text = re.sub(r"\([^)]*\)|@[^,;\u3001]*", " ", text)
    return [float(n) / float(d or 1) * _PREFIX[pre] for n, d, pre in re.findall(
        r"(\d+(?:\.\d+)?)(?:/(\d+))?\s*([mku\u00b5\u03bc]?)" + unit + r"\b",
        text)]


def _shapes(text: str) -> set[str]:
    """The surge shapes (rise/fall in us) a rating is given for."""
    return set(re.findall(r"\b(8/20|10/1000)(?!\d)", text))


def _same_point(got: str, watts: list[float]) -> str:
    """The figures of "5A (Ta), 40A (Tc)" to hold against ours, which
    dissipates `watts`: the (Ta) ones when ours is an air figure, else the
    (Tc) ones. A (Tc) figure alone always counts, as the most the part can do
    in air too; a (Ta) one never counts against a case figure or an unknown."""
    parts = [p for p in re.split(r"[,;\u3001]", got) if p.strip()]
    air = [p for p in parts if "(ta)" in p.lower()]
    if air and watts and max(watts) <= _AIR_MAX_W:
        return ",".join(air)
    return ",".join(p for p in parts if p not in air)


def _clamps_higher(got: str, own: str, amps: str, own_amps: str) -> bool:
    """Their clamp lets more voltage through than ours at no more current.
    Without both currents the two voltages say nothing about each other."""
    volts, own_v = _amounts(got, "V"), _amounts(own, "V")
    at, own_at = _amounts(amps, "A"), _amounts(own_amps, "A")
    if not (volts and own_v and at and own_at):
        return False
    return min(volts) > max(own_v) * 1.01 and max(at) <= min(own_at) * 1.01


def _weaker(hit: dict, ours: dict[str, str]) -> str:
    """Which ratings of the hit are worse than ours ("surge power 150W, ours
    600W@8/20us"), "" when none is or none can be compared. A dual clamp gives
    two figures where the other side gives one, so a rating counts only when
    the hit's highest is below our lowest."""
    def bare(name):
        return name.replace(" ", "").lower()

    mine = {bare(k): v for k, v in ours.items()}
    theirs = {bare(k): (k, str(v)) for k, v in
              (hit.get("parameters") or {}).items() if v}

    def find(opens):
        return next((v for k, v in theirs.items()
                     if k.startswith(bare(opens))), None)

    def ours_of(names):
        return next((mine[bare(n)] for n in names if bare(n) in mine), "")

    # the current's value names the surge shape when it isn't the one in the
    # parameter's name; the power's says nothing, so it goes by the current's
    name, amps = find("Current - Peak Pulse") or ("", "")
    surge = _shapes(amps) or _shapes(name)
    watts = _amounts(ours_of(_DISSIPATION), "W")
    low = []
    for words, unit, lcsc, opens in _RATINGS:
        own = ours_of(lcsc)
        got = (find(opens) or ("", ""))[1]
        held = _same_point(got, watts) if opens in _AT_25C else got
        a, b = _amounts(own, unit), _amounts(held, unit)
        if not a or not b:
            continue
        if (words.startswith("surge") and surge and _shapes(own)
                and not surge & _shapes(own)):
            continue
        if max(b) < min(a) * 0.99:       # 62.5mW is also listed as 0.063W
            low.append(f"{words} {got}, ours {own}")
    own, own_amps = (ours_of((n,)) for n in
                     ("Clamping Voltage", "Peak Pulse Current (Ipp)"))
    got = (find("Voltage - Clamping") or ("", ""))[1]
    if (_clamps_higher(got, own, amps, own_amps)
            and not (surge and _shapes(own_amps)
                     and not surge & _shapes(own_amps))):
        low.append(f"clamping voltage {got}, ours {own}")
    return "; ".join(low)


# What a reel of our own maker's part may cost above another maker's few.
_REEL_EXTRA_USD = 10.0


def _few(hit: dict, qty: int) -> bool:
    """Whether it can be bought now without buying more than `qty`."""
    _, unit, buy = _best_pack(hit, qty)
    return unit is not None and buy <= qty and (hit.get("stock") or 0) >= qty


def _pick(hits: list[dict], mpn: str, maker: str = "",
          table: list[dict] | None = None, footprint: str = "",
          ratings: dict[str, str] | None = None, qty: int = 1
          ) -> dict | None:
    """The hit with this very part number, else None. A keyword search
    answers with something near when it lacks the part (a cable tie for "10m"),
    so any other hit is another part, never a substitute to buy unseen.

    Of several, the first from `maker`, else the first that isn't weaker than
    `ratings`, else the first with `weaker` saying how. Of equals, one that
    sells `qty` from stock goes first. It also goes before `maker`'s own when
    that is only sold in a quantity costing _REEL_EXTRA_USD more; `reel` then
    holds what ours is sold from and costs. The hit's `makers`
    lists every maker selling the number and `ours` is True, False or None
    (one of the two makers is unknown). A hit in a package that isn't the
    footprint's is passed over; when all are, the hit has `wrong_package`."""
    want = mpn.strip().upper()
    own = [h for h in hits if str(h.get("mpn") or "").strip().upper() == want]
    if not own:
        return None
    wrong = [_wrong_package(h, footprint) for h in own]
    if all(wrong):
        return {**own[0], "makers": [], "ours": None,
                "wrong_package": f"{own[0].get('manufacturer') or 'this'}'s "
                f"{own[0].get('distributor_pn') or mpn}: {wrong[0]}"}
    own = [h for h, w in zip(own, wrong) if not w]
    makers = list(dict.fromkeys(h["manufacturer"] for h in own
                                if h.get("manufacturer")))
    table = table or []
    hit = next((h for h in own if maker and h.get("manufacturer")
                and same_maker(maker, h["manufacturer"], table)), None)
    others = [(h, _weaker(h, ratings or {})) for h in own if h is not hit]
    best, weaker = min(others, default=(None, ""),
                       key=lambda o: (bool(o[1]), not _few(o[0], qty)))
    if hit is None:
        return {**best, "makers": makers, "weaker": weaker,
                "ours": False if maker and best.get("manufacturer") else None}
    _, unit, buy = _best_pack(hit, qty)
    if (best and best.get("manufacturer") and not weaker and _few(best, qty)
            and unit is not None and buy > qty):
        few = _best_pack(best, qty)
        if unit * buy > few[1] * few[2] + _REEL_EXTRA_USD:
            return {**best, "makers": makers, "ours": False, "weaker": "",
                    "reel": (buy, round(unit * buy, 2))}
    return {**hit, "makers": makers, "ours": True, "weaker": ""}


class _NoAnswer(Exception):
    """The distributor gave no answer about a part; `limit` when it refuses
    more lookups for now (HTTP 429)."""

    def __init__(self, why: str, limit: bool = False):
        super().__init__(why)
        self.limit = limit


def _refused(resp: dict) -> _NoAnswer:
    if resp.get("status") == 429:
        until = resp.get("resets")
        return _NoAnswer("HTTP 429, lookup limit reached"
                         + (f" until {until}" if until else ""), limit=True)
    return _NoAnswer(f"HTTP {resp.get('status')}")


def _search(provider: str, client, mpn: str, maker: str = "",
            table: list[dict] | None = None, footprint: str = "",
            ratings: dict[str, str] | None = None, qty: int = 1
            ) -> tuple[dict | None, str]:
    """(normalized hit with this MPN | None, why there is none). Raises
    _NoAnswer when the distributor didn't say."""
    if provider == "digikey":
        # 50 is the most one request answers with; a common number (SMBJ15A)
        # has more than ten makers, and ours can be the last
        resp = client.keyword(mpn, limit=50)
        body = resp.get("json")
        if resp.get("status") != 200 or not isinstance(body, dict):
            raise _refused(resp)
        # the exact part can sit in ExactMatches only, beside other Products
        hits = (distributors.digikey_hits(body)
                + distributors.digikey_hits(
                    {"Products": body.get("ExactMatches")}))
    else:
        resp = client.part_number(mpn)
        body = resp.get("json")
        errs = body.get("Errors") if isinstance(body, dict) else None
        if resp.get("status") != 200 or not isinstance(body, dict) or errs:
            raise _NoAnswer(str(errs)[:200]) if errs else _refused(resp)
        hits = [distributors.normalize_mouser(p) for p in
                (body.get("SearchResults") or {}).get("Parts") or []]
    hit = _pick(hits, mpn, maker, table, footprint, ratings, qty)
    if hit:
        return hit, ""
    near = next((h["mpn"] for h in hits if h.get("mpn")), None)
    return None, "no match" + (f" (nearest, not taken: {near})" if near else "")


def price_lines(provider: str, lines: list[dict], transport=None
                ) -> tuple[dict[int, dict] | None, list[str]]:
    """index -> {pn, stock, unit, buy_qty, ext} for one provider, or None when
    its keys are missing or the lookup fails. A line the provider gave no
    answer for has only {not_looked_up: why}, one it sells only in another
    package only {wrong_package: why}. Never raises."""
    missing = distributors.missing_credentials(provider)
    if missing:
        return None, [f"{provider}: prices not looked up (no {', '.join(missing)})"]
    warns: list[str] = []
    out: dict[int, dict] = {}
    try:
        client = (distributors.DigiKeyClient if provider == "digikey"
                  else distributors.MouserClient).from_env(transport=transport)
        table = dsresolve.load_makers()
        limit = ""
        for i, line in enumerate(lines):
            if not line["mpn"]:
                continue
            if limit:
                out[i] = {"not_looked_up": limit}
                continue
            try:
                hit, err = _search(provider, client, line["mpn"],
                                   line["manufacturer"], table,
                                   line.get("footprint", ""),
                                   line.get("attributes"), line["qty"])
            except _NoAnswer as exc:
                out[i] = {"not_looked_up": str(exc)}
                if exc.limit:
                    limit = str(exc)
                else:
                    warns.append(f"{provider}: {line['mpn']} "
                                 f"({','.join(line['refs'])}) not priced, "
                                 f"NOT LOOKED UP: {exc}")
                continue
            if hit is None:
                warns.append(f"{provider}: {line['mpn']} ({','.join(line['refs'])})"
                             f" not priced: {err}")
                continue
            if hit.get("wrong_package"):
                out[i] = {"wrong_package": hit["wrong_package"]}
                warns.append(f"{provider}: {line['mpn']} "
                             f"({','.join(line['refs'])}) not priced, WRONG "
                             f"PACKAGE: {hit['wrong_package']}")
                continue
            if hit["ours"] is False:
                warns.append(
                    f"{provider}: {line['mpn']} ({','.join(line['refs'])}) is "
                    f"{hit['manufacturer']}'s part, ours is "
                    f"{line['manufacturer']}'s: compare the pinouts and "
                    "ratings before buying it")
            if hit["weaker"]:
                warns.append(
                    f"{provider}: {line['mpn']} ({','.join(line['refs'])}) "
                    f"from {hit.get('manufacturer') or 'an unnamed maker'} is "
                    f"WEAKER: {hit['weaker']}")
            pn, unit, buy = _best_pack(hit, line["qty"])
            if buy > line["qty"]:
                warns.append(
                    f"{provider}: {line['mpn']} ({','.join(line['refs'])}) is "
                    f"sold from {buy} up, ${unit * buy:.2f}; the build needs "
                    f"{line['qty']}")
            out[i] = {"pn": pn,
                      "manufacturer": hit.get("manufacturer") or "",
                      "makers": hit["makers"], "ours": hit["ours"],
                      "weaker": hit["weaker"], "reel": hit.get("reel"),
                      "stock": hit.get("stock"), "unit": unit, "buy_qty": buy,
                      "ext": round(unit * buy, 4) if unit is not None else None}
        if limit:
            left = [",".join(lines[i]["refs"]) or lines[i]["mpn"]
                    for i, p in out.items() if p.get("not_looked_up") == limit]
            warns.append(f"{provider}: {limit}: {len(left)} of "
                         f"{sum(1 for ln in lines if ln['mpn'])} lines NOT "
                         "LOOKED UP, so this list is incomplete; rebuild it "
                         "once the limit resets: " + "; ".join(left))
    except Exception as exc:  # noqa: BLE001 - a lookup never fails the fab step
        return None, [f"{provider}: prices not looked up "
                      f"({type(exc).__name__}: {exc})"]
    return out, warns


# ----------------------------------------------------------------- output
def _notes(line: dict, priced: dict) -> str:
    notes = list(line["classes"])
    if line["mpn_source"] == "lcsc":
        notes.append("MPN from LCSC data")
    if line.get("instead_of"):
        notes.append(f"SECOND PART: in place of {line['instead_of']}"
                     + (f", {line['why']}" if line["why"] else ""))
    if priced.get("wrong_package"):
        notes.append(f"WRONG PACKAGE, not taken: {priced['wrong_package']}")
    if priced.get("not_looked_up"):
        notes.append(f"NOT LOOKED UP: {priced['not_looked_up']}")
    if priced.get("ours") is False:
        notes.append(f"OTHER MAKER: this is {priced['manufacturer']}'s, "
                     f"ours is {line['manufacturer']}'s"
                     + ("" if not priced.get("reel") else
                        ", sold from {} up for ${:.2f}".format(*priced["reel"])))
    elif len(priced.get("makers", [])) > 1 and not line["manufacturer"]:
        notes.append("MAKER NOT CHECKED: sold under this number by "
                     + ", ".join(priced["makers"]))
    if priced.get("weaker"):
        notes.append(f"WEAKER: {priced['weaker']}")
    if priced.get("buy_qty", 0) > line["qty"]:
        notes.append(f"MINIMUM ORDER {priced['buy_qty']}")
    return "; ".join(notes)


def _num(v) -> str:
    return "" if v is None else (f"{v:.4f}".rstrip("0").rstrip(".")
                                 if isinstance(v, float) else str(v))


def _rows(provider: str, lines: list[dict], priced: dict | None) -> list[dict]:
    f = DIGIKEY_FIELDS if provider == "digikey" else MOUSER_FIELDS
    rows = []
    for i, line in enumerate(lines):
        p = (priced or {}).get(i, {})
        # the maker of the part number in the row, which isn't always ours
        maker = (p.get("manufacturer") if p.get("ours") is False
                 else line["manufacturer"] or p.get("manufacturer", ""))
        vals = [p.get("pn", ""), maker,
                line["mpn"], ",".join(line["refs"]), str(line["qty"]),
                _notes(line, p), line["comment"], line["lcsc"],
                _num(p.get("stock")), _num(p.get("unit")), _num(p.get("ext"))]
        rows.append(dict(zip(f, vals)))
    return rows


def _write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def _total(lines: list[dict], priced: dict | None) -> dict:
    if priced is None:
        return {"looked_up": False}
    unpriced = [",".join(lines[i]["refs"]) or lines[i]["mpn"]
                for i in range(len(lines))
                if lines[i]["mpn"] and priced.get(i, {}).get("ext") is None]
    short = [lines[i]["mpn"] for i, p in priced.items()
             if isinstance(p.get("stock"), int) and p["stock"] < p["buy_qty"]]
    return {"looked_up": True,
            "total_usd": round(sum(p["ext"] for p in priced.values()
                                   if p.get("ext") is not None), 2),
            "lines_priced": sum(1 for p in priced.values()
                                if p.get("ext") is not None),
            "lines_unpriced": unpriced,
            "not_looked_up": [",".join(lines[i]["refs"]) or lines[i]["mpn"]
                              for i, p in priced.items()
                              if p.get("not_looked_up")],
            "short_stock": short}


def no_stock(lines: list[dict], priced: dict[str, dict | None]) -> list[dict]:
    """Placed buy lines that no distributor looked up holds in stock at the
    build quantity (no match, or a stated stock below what is bought), so the
    build would force a substitute (#1603). A part sold only in another
    package is no offer. A hit whose stock is not stated
    counts as an offer: it cannot be told short. So does a line a distributor
    gave no answer for. A line with no assembly
    class counts as placed. Empty when nothing was looked up."""
    looked = {k: v for k, v in priced.items() if v is not None}
    if not looked:
        return []
    out = []
    for i, line in enumerate(lines):
        if not line["mpn"] or (line.get("classes") and not any(
                c in PLACED_CLASSES for c in line["classes"])):
            continue
        stock = {}
        for prov, got in looked.items():
            p = got.get(i)
            if p and p.get("wrong_package"):
                p = None
            stock[prov] = p.get("stock") if p else None
            if p and not (isinstance(p.get("stock"), int)
                          and p["stock"] < p["buy_qty"]):
                break
        else:
            out.append({"mpn": line["mpn"], "refs": line["refs"],
                        "value": line["comment"], "qty": line["qty"],
                        "stock": stock})
    return out


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _asked(lines: list[dict], boards: int) -> str:
    """What a list is made from: its lines, the boards it is for, the
    distributors with a key, and this script. One change asks again."""
    return _sha(json.dumps(
        [lines, boards, [distributors.missing_credentials(p)
                         for p in distributors.PROVIDERS],
         _sha(Path(__file__).read_bytes())],
        sort_keys=True, default=str).encode())


def _as_made(cost_path: Path, paths: dict[str, Path], asked: str,
             any_age: bool = False) -> dict | None:
    """The cost file of a list that can stay as it is: same lines, looked up
    less than KEEP_HOURS ago (or `any_age`) with every line answered, files
    untouched."""
    try:
        cost = json.loads(cost_path.read_text(encoding="utf-8"))
        made = cost["made"]
        age = (datetime.now(timezone.utc)
               - datetime.fromisoformat(made["at"])).total_seconds()
        if (made["asked"] == asked
                and (any_age or 0 <= age < KEEP_HOURS * 3600)
                and not any(cost[p].get("not_looked_up") for p in paths)
                # a lookup that failed outright is tried again
                and all(cost[p]["looked_up"]
                        or distributors.missing_credentials(p) for p in paths)
                and all(_sha(f.read_bytes()) == made["files"][p]
                        for p, f in paths.items())):
            return cost
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def write(bom_full: list[dict], out_dir: Path, ws_name: str,
          parts_dir: Path | None = None, boards: int = 1,
          lookup_prices: bool = True, transport=None,
          refresh: bool = False) -> dict:
    """Write the two distributor BOMs (and the cost file when priced).
    Returns a report dict whose `warnings` the caller prints on stderr. A list
    made from the same lines a short while ago is left alone (`kept`: when it
    was made) unless `refresh`."""
    if boards < 1:
        raise ValueError(f"boards must be >= 1, got {boards}")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = build_lines(bom_full, lcsc_index(parts_dir), boards)
    paths = {p: out_dir / f"{ws_name}_BOM_{p}.csv"
             for p in distributors.PROVIDERS}
    cost_path = out_dir / f"{ws_name}_BOM_cost.json"
    asked = _asked(lines, boards)
    if not refresh:
        # with lookups off an older priced list still beats a blank one
        cost = _as_made(cost_path, paths, asked, any_age=not lookup_prices)
        if cost:
            made = cost["made"]
            return {"digikey": str(paths["digikey"]),
                    "mouser": str(paths["mouser"]), "cost": str(cost_path),
                    "boards": boards, "lines": len(lines),
                    "priced": {p: cost[p]["looked_up"] for p in paths},
                    "missing_mpn": made["missing_mpn"],
                    "no_stock": cost["no_stock"], "kept": made["at"],
                    "warnings": [*made["warnings"],
                                 f"same lines as the lists made {made['at']}, "
                                 "so those stay and nothing was looked up; "
                                 "--refresh-prices asks again"]}

    warnings: list[str] = []
    no_mpn = [",".join(ln["refs"]) or ln["comment"] for ln in lines
              if not ln["mpn"]]
    if no_mpn:
        warnings.append("no MPN (left blank in the distributor BOMs): "
                        + "; ".join(no_mpn))

    priced: dict[str, dict | None] = {}
    for prov in distributors.PROVIDERS:
        if lookup_prices:
            priced[prov], w = price_lines(prov, lines_for(prov, lines),
                                          transport)
            warnings += w
        else:
            priced[prov] = None
            warnings.append(f"{prov}: prices not looked up (lookup off)")

    short = no_stock(lines, priced)
    if short:
        names = {"digikey": "Digi-Key", "mouser": "Mouser"}
        from_ = " or ".join(names.get(k, k) for k, v in priced.items()
                            if v is not None)
        warnings.append(
            f"no in-stock {from_} offer at the build quantity, so a "
            "substitute may be forced; review it before release: "
            + "; ".join(f"{s['mpn']} ({','.join(s['refs'])}, "
                        f"{s['value'] or 'no value'}, {s['qty']} needed)"
                        for s in short))

    for prov, p in paths.items():
        _write_csv(p, DIGIKEY_FIELDS if prov == "digikey" else MOUSER_FIELDS,
                   _rows(prov, lines_for(prov, lines), priced[prov]))

    looked = any(v is not None for v in priced.values())
    if looked:
        totals = {prov: _total(lines_for(prov, lines), priced[prov])
                  for prov in distributors.PROVIDERS}
        done = {k: v["total_usd"] for k, v in totals.items() if v["looked_up"]}
        low = min(done, key=done.get)
        cost = {"board": ws_name, "boards": boards, "currency": "USD",
                "lines": len(lines), **totals, "no_stock": short,
                # a total with lines not looked up is too low to call cheaper
                "cheaper": (low if len(done) == 2
                            and not totals[low]["not_looked_up"] else None),
                "made": {"at": datetime.now(timezone.utc).isoformat(
                             timespec="seconds"),
                         "asked": asked, "missing_mpn": no_mpn,
                         "warnings": warnings,
                         "files": {p: _sha(f.read_bytes())
                                   for p, f in paths.items()}}}
        cost_path.write_text(json.dumps(cost, indent=1) + "\n",
                             encoding="utf-8")

    return {"digikey": str(paths["digikey"]), "mouser": str(paths["mouser"]),
            "cost": str(cost_path) if looked else None, "kept": None,
            "boards": boards, "lines": len(lines),
            "priced": {k: v is not None for k, v in priced.items()},
            "missing_mpn": no_mpn, "no_stock": short, "warnings": warnings}


def default_ws_name(out_dir: Path, fallback: str) -> str:
    """The workspace dir name when out_dir is a workspace's fab/."""
    d = Path(out_dir).resolve()
    return d.parent.name if d.name == "fab" else fallback


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bom-full", required=True, help="BOM-full.csv to read")
    ap.add_argument("--out-dir", required=True, help="where the files go")
    ap.add_argument("--ws-name", help="file prefix (default: the workspace "
                    "dir that holds BOM-full.csv's fab/)")
    ap.add_argument("--parts-dir", help="LCSC data for blank MPNs (default: "
                    "the workspace's parts/)")
    ap.add_argument("--boards", type=int, default=1,
                    help="multiply per-board quantities (default 1)")
    ap.add_argument("--no-price-lookup", action="store_true",
                    help="skip the distributor APIs even with keys set")
    ap.add_argument("--refresh-prices", action="store_true",
                    help="look every line up again, even when the files were "
                         f"made from the same lines under {KEEP_HOURS} h ago")
    ap.add_argument("--out", help="write JSON report here instead of stdout")
    args = ap.parse_args(argv)
    src = Path(args.bom_full)
    try:
        parts_dir = (Path(args.parts_dir) if args.parts_dir
                     else src.resolve().parent.parent / "parts")
        rep = write(read_bom_full(src), Path(args.out_dir),
                    args.ws_name or default_ws_name(src.parent, src.stem),
                    parts_dir=parts_dir, boards=args.boards,
                    lookup_prices=not args.no_price_lookup,
                    refresh=args.refresh_prices)
    except Exception as exc:  # noqa: BLE001 (SPEC: any error -> exit 2)
        rep = {"script": "distributor_bom", "status": "error",
               "error": f"{type(exc).__name__}: {exc}"}
        code = 2
    else:
        rep = {"script": "distributor_bom", "status": "pass", **rep}
        for w in rep["warnings"]:
            print(f"distributor_bom: {w}", file=sys.stderr)
        code = 0
    text = json.dumps(rep, indent=1)
    (Path(args.out).write_text(text, encoding="utf-8") if args.out
     else print(text))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
