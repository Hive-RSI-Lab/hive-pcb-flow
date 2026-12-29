#!/usr/bin/env python
"""order_submit.py - order manifest, API quote, and SAFETY-GATED create (P10).

SPEC P10 is explicit: "Payment/final submission is always human." The default
flow therefore never spends money. It:

  1. verifies the fab package is present and internally consistent (gerber zip,
     BOM, CPL) and hashes every artefact,
  2. snapshots the board spec + the chosen quote row,
  3. writes fab/order.json - the traceability record (SPEC P10: order number,
     spec snapshot, gerber hash). The workspace's fab/order.json is ALWAYS
     the record of truth: it is read for prior state and written on every
     run regardless of --out (--out merely adds a copy of the payload
     elsewhere). A rebuild DEEP-MERGES the existing api block (esp.
     api.order) and preserves prior non-generated human_steps (the
     "BOARD-SPECIFIC ..." class survives verbatim forever), so a re-run
     never clobbers a placed-order record or hand-written order notes,
  4. emits the manual-submission deep links, including the JLCDFM upload step
     (V6: JLCDFM has no public API - that second opinion is semi-manual by
     design), and the exact human actions left.

JLCPCB Open API legs (lib/jlcapi.py; contract researched in
ai-library/jlcpcb-openapi-2026/contract.md; pcbParam per the hendley
api-reference PcbOrderCraftData table, the contract's [SDK/PDF] source):

  --api         QUOTE-ONLY: uploadGerber -> audit/get -> calculate, with
                pcbParam built from the spec snapshot + quote spec + the
                stackup-derived copper weight (architecture/stackup.md
                `## Chosen stackup: ID` heading, e.g. JLC2313_1.6_2oz -> "2"), and
                castellatedHoles 1 exactly when the board has castellated
                pads (spec_snapshot.castellated_pads, lib/castellation.py;
                a castellated board also gets a human step naming the
                option). A board with gold fingers (spec_snapshot.
                gold_fingers) refuses: JLC's codes for them are not
                published. viaCovering and the remark come from the board's
                vias too (via_order_fields): a filled or capped board
                refuses until the POFV code is known, never goes tented,
                and unfilled via-in-pad is named in orderDetailsRemark.
                Writes
                fab/api_quote.json (REAL price vs our estimate, shipList,
                achieveDateList, audit findings, the quoted gerber sha256)
                and records the verdict in order.json's api block. NEVER
                calls create. HTTP 403 means the service scope is still under
                review - that is a REPORTED outcome (verdict scope_pending,
                exit 0), not an error: it proves the signing works.

  --api-create  !!! REAL MONEY !!! The ONLY code path that calls pcb/create.
                JLCPCB has NO sandbox or test mode: a successful create places
                a real factory order, and payment mechanics are UNVERIFIED -
                the platform may auto-deduct the prepaid JLC Balance. Guards:
                  * order-readiness (order_readiness): any manifest status but
                    ready_for_human refuses, whatever made it so - a missing
                    artifact, a MATERIAL, CASTELLATED or VIA-FILL mismatch, an
                    invalid release, or a status added later (a whitelist),
                  * LAYER GUARD: 4+ layer boards refuse outright - JLC's own
                    create returns an unclassifiable code 2 for them and
                    offers no way to ask whether an ambiguous create landed;
                    4L ordering is the web-cart path (see agents/ordering.md),
                  * created-latch: refuses when the CANONICAL fab/order.json
                    already records ANY order - api.order ids, a "created"
                    verdict, or a WEB order_number recorded via
                    --order-number - --out cannot sidestep it (reordering
                    requires manually clearing the record),
                  * ambiguous-attempt block: an api.create_attempt record is
                    pre-armed ON DISK immediately before the transport call;
                    a record left "in_flight" (crash / transport loss
                    mid-create) or "failed:unknown_error"/"failed:error"
                    (JLC answered ambiguously) refuses every later create
                    until a human verifies the portal and manually clears
                    api.create_attempt. Unambiguous rejections
                    (bad_signature/scope_pending/ip_blocked/rate_limited)
                    do not block a retry; any OTHER state, or none,
                    refuses too (a whitelist, not a blacklist),
                  * --api-quote-file: a FRESH (<24 h, not future-dated)
                    api_quote.json written by a --api run,
                  * design binding: the current package's NORMALIZED design
                    hash (lib/fabhash.py - export timestamps stripped) must
                    equal the one recorded at quote time. The order still goes
                    out against the quoted fileKey, i.e. the bytes JLC audited;
                    a harmless re-export no longer invalidates the quote, a
                    real copper change still does,
                  * board binding: create sends the quote's pcbParam verbatim,
                    so its plateType, material remark, castellatedHoles and via
                    fields must still order what the board asks for; on a
                    board with controlled-impedance nets so must impedanceFlag,
                    the stackup named in the remark, layer and inner copper,
                  * freight attestation: shipping_method must be one of the
                    QUOTED shipList options and its recorded cost must match;
                    the grand total must equal real_price + freight,
                  * qty cross-check: the attested qty must equal the qty the
                    calculate request actually priced (pcbParam.qty),
                  * --confirm "<board> <qty>pcs <grand_total>": grand_total =
                    real_price + selected freight, exactly as recorded in
                    api_quote.json (typo-proof human token - the human proves
                    they read the real all-in quote).
                Optional --ship-json may contain ONLY shippingAddress /
                billingAddress / taxOrVATNumber / billingAddressFlag (any
                other key refuses - quote-binding fields are not overridable).
                shippingMethod comes from the api quote's recorded
                shipping_method (first shipList option - review it in
                api_quote.json before confirming). Tests must NEVER point
                this path at a live transport - mock the session.

Release attestation (U5, codex C1): a fab dir inside a GOVERNED workspace
(state.json beside it) orders through its release attestation or not at
all. The manifest carries a `release` block (release_governance ->
releaselib.verify); a governed workspace whose fab/attestation.json is
missing or invalid gets manifest status `not_order_ready` (exit 1) and the
API legs refuse BEFORE any network call (exit 2). When the attestation is
valid, its manufacturing options are LAW: --copper-oz that contradicts the
attested copper weight refuses instead of waiving (the pd-trigger 1 oz
case), quote-spec mismatches refuse, and --api-create additionally binds
the on-disk package to the ATTESTED design hash. Bare fab dirs with no
state.json stay on the legacy manifest flow (nothing recorded to attest).

Upkeep latch (#1675): a governed workspace created on or after UPKEEP_SINCE
also needs a passing run-closing upkeep record (log/upkeep.json, checked by
upkeep.do_check offline; reference/upkeep.md). Missing, failing or
uncheckable, the manifest carries `upkeep_problems`, status
`not_order_ready` (exit 1), and the API legs refuse before any network call.
Boards created before the cutoff never had the step and reorder unchanged.

Picture stop: a governed workspace of any age also needs the person's answer
to stop 4, the routed board (lib/stoplib.py, scripts/picture_stop.py). Without
one, or with the layout changed since, the manifest carries `picture_problems`
and the package is `not_order_ready` the same way.

Stackup and parts (#1613, lib/orderchecks.py): a board whose constraints.json
gives nets an impedance is ordered with impedance control on, on the stackup
architecture/stackup.md chose; `stackup_problems` lists what disagrees. With
--inventory, every Extended part of BOM.csv whose stock is below its quantity
per board x the build quantity is in `inventory_problems` with the quantity to
buy; without it those parts are only listed for the person.

CLI:
  order_submit.py --pcb board.kicad_pcb --fab-dir fab/ [--quote quote.json]
                  [--qty 5] [--inventory stock.csv] [--api]
                  [--api-create --api-quote-file q.json
                   --confirm "<board> <qty>pcs <total>" [--ship-json s.json]]
                  [--order-number N] [--out fab/order.json]
Exit 0 ready-for-human (incl. API verdicts ok / scope_pending / created)
/ 1 package incomplete or not order-ready (governed, attestation
missing/invalid) / 2 error (missing creds, bad signature, IP block, rate
limit, refused confirm/latch/whitelist/binding/attestation, transport
failure).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import castellation  # noqa: E402
import check_mounting  # noqa: E402
import fabhash  # noqa: E402
import fabmaterial  # noqa: E402
import jlcapi  # noqa: E402
import orderchecks  # noqa: E402
import releaselib  # noqa: E402
import safelib  # noqa: E402

# JLCPCB Open API pcb/create refuses 4+ layer boards: three live attempts on
# a 4L board all returned HTTP 200 {"code": 2, "message": "unknown_error"}
# while a 2L board created successfully from the same account, API, ship
# method and payload shape - and `calculate` prices 4L correctly, so only
# `create` is affected (LEARNINGS 2026-07-30 [ordering]). Until JLC support
# explains code 2, 4+ layer ordering is the WEB path.
API_CREATE_MAX_LAYERS = 2
JOURNAL_NAME = "order_attempts.jsonl"   # U12 append-only attempt journal

# pcb/audit is asynchronous on JLC's side: right after upload it returns
# business code 2501 (no_audit_result_error) until their DFM run finishes
# (live-observed 2026-07-29).
AUDIT_PENDING_CODE = 2501
AUDIT_POLL_DELAYS_S = (5.0, 10.0, 15.0)
_sleep = time.sleep  # test seam

JLCDFM_URL = "https://jlcdfm.com/"
JLC_QUOTE_URL = "https://cart.jlcpcb.com/quote"
API_ENV = ("HWDE_JLCPCB_APPID", "HWDE_JLCPCB_KEY", "HWDE_JLCPCB_SECRET")
# Same vars as jlcapi.PROBE_ENV; read through jlcapi.cred_env so the
# pre-rename AIEE_* spelling still counts as set.
API_QUOTE_MAX_AGE_H = 24.0
API_QUOTE_MAX_SKEW_S = 300.0    # future fetched_at beyond this = broken clock

# pcbParam enum maps (hendley PcbOrderCraftData table). surface finish:
# 0 HASL-lead, 1 LF-HASL, 2 ENIG - we never choose leaded, HASL -> 1.
SURFACE_FINISH_CODE = {"HASL": 1, "LF-HASL": 1, "HASL-LF": 1, "ENIG": 2}
PCB_COLOR_CODE = {"green": 0, "red": 1, "yellow": 2, "blue": 3, "white": 4,
                  "black": 5, "purple": 6}
# --ship-json may carry ONLY these create-payload keys (hendley create table:
# address/tax fields). Everything else - fileKey, pcbParam, orderType,
# shippingMethod, achieveDate, batchNum - is bound by the quote/flow and must
# not be overridable from a side file.
SHIP_JSON_KEYS = {"shippingAddress", "billingAddress", "taxOrVATNumber",
                  "billingAddressFlag"}

_OZ_ID_RE = re.compile(r"_(\d+(?:\.\d+)?)\s*oz\b", re.IGNORECASE)
_OZ_MENTION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*oz\b", re.IGNORECASE)
# File paths inside an order note. A folder's name is no order note: a run in
# /dev/shm/hwde-test-Drf9OZ/ was refused for "9 oz". The two steps this script
# writes a path into may hold spaces in it; any other absolute path ends at the next one. Its first folder
# starts with a letter, "." or "_", so "1oz /2oz/" is still read.
_OWN_STEP_PATH_RE = re.compile(
    r"^(?:Upload .*\.zip(?= to " + re.escape(JLCDFM_URL) + ")"
    r"|API quote in .*\.json(?=: REAL grand total ))")
_ABS_PATH_RE = re.compile(
    r"(?<![\w.])(?:[A-Za-z]:)?[\\/][A-Za-z._][^\s\\/]*[\\/]\S*")

# Prefixes of every human_steps line THIS script generates (run() boilerplate
# + API-leg notes). Anything else in a prior order.json - hand-written
# board-specific notes like "BOARD-SPECIFIC: 2oz copper MUST..." - is
# preserved verbatim across rewrites (they are order-safety evidence: the
# copper-mismatch guard greps them).
_GENERATED_STEP_PREFIXES = (
    "Upload ",
    "If assembling:",
    "PCBA TYPE:",
    "Review, then pay.",
    "JLCPCB API scope approval pending",
    "API quote in ",
    "API order created:",
    "IPC-D-356 NETLIST:",
    "VIA-FILL",
    "VIA-IN-PAD:",
    "MATERIAL MISMATCH:",
    "MATERIAL NOT OFFERED:",
    "HIGH-FREQUENCY MATERIAL:",
    "CASTELLATED:",
    "CASTELLATED MISMATCH:",
    "GOLD FINGERS:",
    "BOARD NOT READ:",
    *orderchecks.STEP_PREFIXES,
    "UPKEEP ",
    "LAYOUT NOT SEEN:",
)

# What run() found wrong with the package, by manifest key. Each one makes it
# not_order_ready; order_readiness and the API legs read this one list.
_PROBLEM_KEYS = ("material_problems", "castellation_problems",
                 "gold_finger_problems",
                 "via_fill_problems", "board_problems", "stackup_problems",
                 "inventory_problems", "upkeep_problems", "picture_problems")

# The run-closing upkeep step (reference/upkeep.md, #1675): a governed board
# whose state.json was created on or after this date orders only with a
# passing log/upkeep.json. Boards created before it never had the step, so
# their reorders are unchanged.
UPKEEP_SINCE = "2026-12-03"
ORDER_READY = "ready_for_human"

# pcbParam.viaCovering. 1 is what every recorded calculate sent (tented).
VIA_COVERING_TENTED = 1
# TODO(POFV-enum): the code for epoxy filled & capped. No calculate has run it
# and none is recorded, so a filled board refuses at the API legs instead of
# sending a guess that buys another process. To resolve it, run one credentialed
# calculate on a 4-layer board: the right code makes pcbCostInfo.viaCoveringMoney
# non-zero (reference/jlc_pricing.yaml via_fill_epoxy: 17.33 at 5 x 91 x 70 mm).
VIA_COVERING_POFV = None
_VIA_REMARK_PREFIX = "Via-in-pad:"
_VIA_REMARK_MAX_REFS = 6


class ApiRefused(RuntimeError):
    """The API leg refused to proceed (mismatched confirm token, created-
    latch, stale/future quote, whitelist or gerber-binding violation, create
    rejected). CLI exit 2; the manifest is still written. `recorded` marks
    that a classified failure verdict is already in the api block."""

    def __init__(self, msg: str, recorded: bool = False):
        super().__init__(msg)
        self.recorded = recorded


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _find(fab_dir: Path, *patterns: str) -> Path | None:
    for pat in patterns:
        hits = sorted(fab_dir.glob(pat))
        if hits:
            return hits[0]
    return None


def _zip_netlist(zip_path) -> str | None:
    """The IPC-D-356 member of the gerber zip (fab_export ships one)."""
    import zipfile
    if not zip_path:
        return None
    try:
        with zipfile.ZipFile(zip_path) as zf:
            hits = sorted(n for n in zf.namelist()
                          if n.lower().endswith((".ipc", ".d356")))
    except (OSError, TypeError, zipfile.BadZipFile):
        return None
    return hits[0] if hits else None


def collect_package(fab_dir: Path) -> tuple[dict, list[str]]:
    """Locate + hash the deliverables. -> (artifacts, missing)."""
    artifacts: dict = {}
    missing: list[str] = []

    zip_path = _find(fab_dir, "*_gerbers.zip", "*.zip")
    if zip_path is None:
        missing.append("gerber zip")
    else:
        # sha256 = "is this the exact file I quoted"; design_sha256 =
        # "is this the same DESIGN" (headers/timestamps stripped). Only the
        # second survives a re-export (LEARNINGS [fab_export][jlcapi]).
        artifacts["gerber_zip"] = {"path": str(zip_path),
                                   "sha256": sha256(zip_path),
                                   "design_sha256": fabhash.design_hash(zip_path),
                                   "bytes": zip_path.stat().st_size}
    for label, pats in (("bom", ("BOM.csv", "*BOM*.csv")),
                        ("cpl", ("CPL.csv", "*CPL*.csv", "*-pos.csv"))):
        p = _find(fab_dir, *pats)
        if p is None:
            missing.append(f"{label.upper()}.csv")
        else:
            artifacts[label] = {"path": str(p), "sha256": sha256(p),
                                "bytes": p.stat().st_size}
    return artifacts, missing


def _api_available() -> tuple[bool, str]:
    missing = [v for v in API_ENV if not jlcapi.cred_env(v)]
    if not missing:
        return True, "credentials present"
    return False, ("JLCPCB Open API credentials incomplete - missing "
                   f"{' and '.join(missing)}. HWDE_JLCPCB_KEY/"
                   "HWDE_JLCPCB_SECRET come from the api.jlcpcb.com console "
                   "API key page (may already be set as user env vars); "
                   "HWDE_JLCPCB_APPID is the console application's App ID. "
                   "Service scopes also need portal approval (Permission "
                   "Setting)")


# ------------------------------------------------------------------ API legs

def _make_session():
    """Split out so tests can monkeypatch a mock session in."""
    return jlcapi.session_from_env()


def _num_str(v) -> str:
    return v if isinstance(v, str) else str(v)


def _to_num(v):
    """float(v) or None - shipList costs arrive as strings ("20.00")."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _known_stackups() -> dict:
    """{name: outer copper oz} from reference/stackups.yaml (retired entries
    included - a shipped board may have been built on one)."""
    try:
        import yaml
        doc = yaml.safe_load(
            (SCRIPTS.parent / "reference" / "stackups.yaml")
            .read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - reference data is advisory here
        return {}
    out = {}
    for name, s in ((doc or {}).get("stackups") or {}).items():
        coppers = [ly for ly in s.get("stack", []) if ly.get("type") == "copper"]
        if coppers:
            out[name] = float(coppers[0].get("copper_oz", 1.0))
    return out


def derive_copper_oz(workspace: Path) -> tuple[float | None, str]:
    """Outer copper weight (oz) from architecture/stackup.md's `Chosen`
    section. -> (oz, source_note); **oz is None when it cannot be derived**
    and the caller must REFUSE rather than guess.

    Copper weight has no producer in spec_snapshot/quote.json, so this doc is
    the single source of truth for it - and it is a board-killer: quoting a
    2 oz design at 1 oz builds the wrong board. The old version defaulted to
    1 oz on any parse miss (and blamed a missing file for it), which defeats
    _check_oz_mentions silently and by default (LEARNINGS 2026-07-30
    [order_submit][stackup]).

    Resolution order, over the Chosen heading AND the lines under it (real
    docs put the id on its own line below a numbered heading):
      1. an explicit oz marker in a stackup id (JLC2313_1.6_2oz -> 2)
      2. a stackup id known to reference/stackups.yaml -> its outer copper
      3. nothing -> (None, why) so the caller refuses
    """
    sm = workspace / "architecture" / "stackup.md"
    if not sm.exists():
        return None, ("no architecture/stackup.md - copper weight cannot be "
                      "derived")
    lines = sm.read_text(encoding="utf-8", errors="replace").splitlines()
    start = None
    for i, line in enumerate(lines):
        # "Chosen" ANYWHERE in a heading, not just "## Chosen:" - real docs
        # number their headings ("## 1. Chosen stackup").
        s = line.lstrip()
        if s.startswith("#") and "chosen" in s.lower():
            start = i
            break
    if start is None:
        return None, ("architecture/stackup.md is present but has NO 'Chosen' "
                      "heading (this is not the same as a missing file)")
    window = [lines[start]]
    for line in lines[start + 1:start + 21]:
        if line.lstrip().startswith("#"):
            break
        window.append(line)
    text = "\n".join(window)
    m = _OZ_ID_RE.search(text)
    if m:
        return float(m.group(1)), f"stackup.md: {lines[start].strip()} ({m.group(0).strip()})"
    for name, oz in sorted(_known_stackups().items(), key=lambda kv: -len(kv[0])):
        if name in text:
            return oz, f"stackups.yaml[{name}].stack[0].copper_oz"
    return None, ("architecture/stackup.md 'Chosen' section names no stackup "
                  "known to reference/stackups.yaml and carries no oz marker")


def _without_paths(step: str) -> str:
    """An order note with its file paths taken out; every other word stays."""
    return _ABS_PATH_RE.sub(" ", _OWN_STEP_PATH_RE.sub(" ", step))


def _check_oz_mentions(man: dict, prior_steps, oz: float,
                       waived: bool = False) -> None:
    """Refuse the quote when order notes demand a heavier copper than the
    derived value (the pd-trigger board-killer: human_steps say '2oz copper
    MUST be selected' while the API quote would go out at 1 oz). With
    waived=True (explicit --copper-oz human override) the mismatch is
    recorded as a permanent waiver note instead of refusing - the guard's
    job is to prevent SILENT downgrades, not human decisions."""
    steps = list(man.get("human_steps") or []) + list(prior_steps or [])
    mentioned = [float(m.group(1)) for s in steps
                 for m in _OZ_MENTION_RE.finditer(_without_paths(str(s)))]
    if mentioned and max(mentioned) > float(oz):
        if waived:
            note = (f"COPPER WAIVER: ordered at {oz:g} oz despite the "
                    f"{max(mentioned):g} oz design note (explicit "
                    "--copper-oz human decision) - current paths sized for "
                    f"{max(mentioned):g} oz are derated on this rev")
            if not any("COPPER WAIVER:" in str(s)
                       for s in man.get("human_steps") or []):
                man["human_steps"].insert(0, note)
            return
        raise ApiRefused(
            f"copper-weight mismatch: order notes mention {max(mentioned):g} "
            f"oz but the derived copperWeight is {oz:g} - quoting at the "
            "wrong copper weight is a board-killer. Fix architecture/"
            "stackup.md (`## Chosen stackup: ID` heading) or the order note so they agree, "
            "or pass an explicit --copper-oz to waive")


def _via_remark(spec: dict) -> str:
    """The remark line for unfilled via-in-pad, or "" when there is none."""
    n = int(spec.get("via_in_pad_unfilled") or 0)
    if not n:
        return ""
    refs = sorted(spec.get("via_in_pad_refs") or [])
    named = ", ".join(refs[:_VIA_REMARK_MAX_REFS])
    if len(refs) > _VIA_REMARK_MAX_REFS:
        named += f" +{len(refs) - _VIA_REMARK_MAX_REFS} more"
    where = f" ({named})" if named else ""
    return (f"{_VIA_REMARK_PREFIX} {n} unfilled via{'' if n == 1 else 's'} in "
            f"SMD pads{where}, no via fill ordered, build as designed.")


def _pcba_step(spec: dict) -> str:
    """The step that picks JLC's Standard assembly, "" when the quote's spec
    isn't on it (order_quote decides; the page offers Economic as well)."""
    pcba = spec.get("pcba") or {}
    if pcba.get("service") != "standard":
        return ""
    codes = spec.get("standard_only_parts") or []
    why = [text for on, text in (
        (spec.get("castellated_pads"), "it has castellated pads"),
        (spec.get("both_sides"), "it has parts on both sides"),
        (codes, f"JLC fits {', '.join(codes)} no other way")) if on]
    step = ("PCBA TYPE: pick 'Standard' for this board, not 'Economic'"
            + (f": {', and '.join(why)}." if why else "."))
    if pcba.get("panel_needed"):
        step += (" Upload the zip, BOM and CPL of the panel, with rails and "
                 "fiducials and at least "
                 f"{pcba.get('min_panel_mm', 70):g} mm a side: the board "
                 "alone is too small for it.")
    return step


def via_order_fields(spec: dict) -> tuple[int, str]:
    """(viaCovering, remark line) for the board's vias, from the BOARD's own
    fill (spec_snapshot, read by board_via_fill). A filled board must not ship
    tented, so it refuses while the POFV code is unknown."""
    if not spec.get("filled_vias"):
        return VIA_COVERING_TENTED, _via_remark(spec)
    if VIA_COVERING_POFV is None:
        raise ApiRefused(
            f"the board has {spec['filled_vias']} filled/capped via(s) and the "
            "viaCovering code for epoxy filled & capped is not known yet "
            "(POFV-enum TODO in order_submit.py), so the API would order them "
            "tented - order on the quote page instead (see the VIA-FILL step)")
    return VIA_COVERING_POFV, ""


def gold_finger_field(spec: dict) -> int:
    """goldFinger for the board's own fingers (spec_snapshot.gold_fingers). The
    documents give 0 = not required and nothing else: no code for "required",
    no bevel field. A card sent as 0 comes back unplated and square-edged, so
    a board with fingers refuses until JLC's codes are known."""
    n = int(spec.get("gold_fingers") or 0)
    if n:
        raise ApiRefused(
            f"the board has {n} gold finger pad(s) and JLC's API codes for "
            "gold fingers and their bevel are not known, so the API would "
            "order a plain square edge - order on the quote page instead (see "
            "the GOLD FINGERS step)")
    return 0


def build_pcb_param(spec: dict) -> dict:
    """calculate/create pcbParam per the hendley api-reference
    PcbOrderCraftData table (the contract's [SDK/PDF] source). Key names
    layer/width/length/qty/thickness come from that table - the earlier
    stencil* guess belonged to the impedance-template request only, and is
    gone. Every Required=yes field is present; each non-obvious default
    cites its source row/example in that doc."""
    layers, qty = spec.get("layers"), spec.get("qty")
    if not layers or not qty:
        raise ApiRefused("spec snapshot lacks layers/qty - pass --quote "
                         "(order_quote.py output) and --qty")
    width, height = spec.get("width_mm"), spec.get("height_mm")
    if not width or not height:
        # refuse LOCALLY instead of sending "width": null and burning the
        # round-trip on a guaranteed param rejection
        raise ApiRefused(
            "spec snapshot lacks width_mm/height_mm - board dimensions are "
            "required by calculate/create; pass --quote (order_quote.py "
            "output measures the outline)")
    oz = spec.get("copper_weight_oz") or 1
    # The laminate (spec_snapshot.material, read from the BOARD's stackup
    # block) picks the product line: a Rogers board goes out as JLC's
    # high-frequency product or not at all - never as the FR-4 default
    # (SI-09: order stackup differs from design).
    material = spec.get("material") or fabmaterial.FR4
    problems = fabmaterial.order_problems(material, spec)
    if problems:
        raise ApiRefused("the order can't be built on the board's laminate: "
                         + "; ".join(problems))
    mrow = fabmaterial.row(material)
    imp = spec.get("impedance") or {}
    defaults = fabmaterial.order_defaults(material)
    finish = str(spec.get("surface_finish") or defaults.get("surface_finish")
                 or "HASL").upper()
    color = str(spec.get("solder_mask_color")
                or defaults.get("solder_mask_color") or "green").lower()
    surface = SURFACE_FINISH_CODE.get(finish, 1)
    covering, via_remark = via_order_fields(spec)
    param = {
        "layer": int(layers),                 # table: "layer - PCB Layer"
        "width": width,                       # table: width (mm)
        "length": height,                     # table: length (mm)
        "qty": int(qty),
        "thickness": spec.get("thickness_mm") or 1.6,
        "pcbColor": PCB_COLOR_CODE.get(color, 0),
        "surfaceFinish": surface,
        # string form per the create example ("copperWeight": "2")
        "copperWeight": "%g" % float(oz),
        "goldFinger": gold_finger_field(spec),  # enum: 0 = not required
        "materialDetails": 0,                 # enum: 0 = FR4 Standard Tg140
        "panelFlag": 0,                       # enum: 0 = single PCB
        "panelByJLCPCB_X": 0,                 # calculate example: 0 when
        "panelByJLCPCB_Y": 0,                 #   panelFlag = 0
        "differentDesign": 1,                 # table: "default value is 1"
        "flyingProbeTest": 2,                 # create example: 2 = 100% test
        # enum: 0 = none, 1 = castellated process. Set from the BOARD's own
        # castellated pads (spec_snapshot.castellated_pads, counted by
        # lib/castellation.py), never from a brief: a board without them
        # must not buy the process, and one with them must not ship as
        # plain holes the fab may leave unplated. The 1 has not yet been
        # through a live calculate (no castellated board has been quoted).
        "castellatedHoles": 1 if spec.get("castellated_pads") else 0,
        "orderDetailsRemark": "",             # required String; no remarks
        # calculate-example value; the 0/1/2 enum is undescribed in the doc
        "cascadeStructure": 1,
        # calculate example: "no". "yes" on a board with controlled-impedance
        # nets (orderchecks.impedance_need); like castellatedHoles 1 it has not
        # yet been through a live calculate. No stackup field is documented,
        # so the remark below names the stackup.
        "impedanceFlag": "yes" if imp.get("order") else "no",
        # isAddCustomerCode/markOnPcb/autoConfirmProductionFile deliberately
        # OMITTED: the doc's calculate example omits them and the live
        # endpoint rejects the "Yes"+2 pairing with code 2708 "The Remove
        # Order Number error" (2026-07-29). They are create-side options;
        # decide them at the first gated live create.
        "plateType": 1,                       # enum: 1 = FR-4
        "viaCovering": covering,              # from the board's vias
        "needTechnics": 0,                    # table: "default value is 0"
        "edgeRounding": False,                # no edge rounding
        # calculate-example pair, verbatim
        "serviceConfigVos": [
            {"serviceConfigCode": "PPBP",
             "serviceConfigShow": "Paper between PCBs",
             "configOptionShow": "No"},
            {"serviceConfigCode": "CPF",
             "serviceConfigShow": "Confirm Production file",
             "configOptionShow": "No"},
        ],
    }
    if material != fabmaterial.FR4:
        # JLC's high-frequency line. plateType 5 is what JLC's own HF quote
        # link sends (jlc_capabilities.yaml materials.<family>.plate_type_
        # source); no credentialed calculate has run it yet, so run() adds a
        # human step to confirm the material on the quote page. The FR-4
        # grade enum (materialDetails 0 = Tg140) does not describe a Rogers
        # board, so it is not sent; impedance control is not sold on this
        # line (materials.<family>.impedance_control: false).
        param["plateType"] = int(mrow["plate_type"])
        param.pop("materialDetails", None)
        if mrow.get("impedance_control") is False:
            param["impedanceFlag"] = "no"
        param["orderDetailsRemark"] = (
            f"Material: {mrow.get('label', material)}; "
            f"thickness {param['thickness']} mm; {finish}")
    # the via line stays last: _check_quote_vias reads from it to the end
    stackup_remark = (f"{orderchecks.REMARK_PREFIX}{imp['stackup']}"
                      if imp.get("order") else "")
    param["orderDetailsRemark"] = "; ".join(
        x for x in (param["orderDetailsRemark"], stackup_remark, via_remark)
        if x)
    if surface == 2:
        # required when surfaceFinish is 2; create-example ENIG thickness
        param["goldThickness"] = 2
    if int(layers) >= 4:
        # inner copper weight is a 4+ layer selection ONLY - live calculate
        # rejects it on 2L with code 2129 "Only boards with four layers or
        # more support the selection of inner copper weight" (2026-07-29).
        #
        # This was previously hardcoded to the create-example's "1", i.e. 1 oz
        # inner copper, on EVERY 4-layer board. That is wrong twice over: JLC's
        # standard 4-layer inner copper is 0.5 oz, so it silently bought a
        # premium (measured: insideCuprumThicknessFee $17.07, 48% of the PCB
        # cost on lumina-carrier) - and, far worse, it fabricates a different
        # stackup than the one the impedance was solved against. lumina-carrier
        # targets 100 ohm differential MDI on JLC04161H-3313, whose inner layers
        # are 17.5 um / 0.5 oz; ordering 35 um inner copper moves the reference
        # spacing and the controlled impedance with it.
        inner = spec.get("inner_copper_weight_oz")
        if inner is None:
            inner = imp.get("inner_oz")   # the stackup the nets were sized on
        if inner is None:
            inner = 0.5          # JLC standard 4-layer inner copper
        param["insideCuprumThickness"] = "%g" % float(inner)
    return param


def _record_api_failure(man: dict, cls: str, resp: dict) -> None:
    note = f"{cls}: {resp.get('message')} (http {resp.get('http_status')}, " \
           f"code {resp.get('code')}, trace {resp.get('trace_id')})"
    remedy = jlcapi.REMEDIATION.get(cls)
    if remedy:
        note += f" - {remedy}"
    man["api"].update({"verdict": cls, "note": note})


def _scope_note(man: dict) -> None:
    note = ("JLCPCB API scope approval pending (signing verified) - "
            "quote via the web flow meanwhile; re-run --api once the "
            "portal shows the PCB service approved.")
    if note not in man["human_steps"]:
        man["human_steps"].insert(0, note)


def _package_problems(man: dict) -> list[str]:
    """What run() found wrong between the board and its quote."""
    return [p for key in _PROBLEM_KEYS for p in man.get(key) or []]


def order_readiness(man: dict) -> list[str]:
    """Why this manifest can't be ordered; empty only when it can. A whitelist:
    a status nobody here has heard of is a reason too."""
    reasons = [f"missing {m}" for m in man.get("missing") or []]
    reasons += _package_problems(man)
    if man.get("status") != ORDER_READY and not reasons:
        reasons.append(f"manifest status {man.get('status')!r}")
    return reasons


def _refuse_via_problems(man: dict) -> None:
    """Refuse an API leg when the vias can't be ordered as the board asks."""
    if man.get("via_fill_problems"):
        raise ApiRefused("; ".join(man["via_fill_problems"]))
    via_order_fields(man["spec_snapshot"])


def _refuse_stackup_mismatch(need: dict | None, pparam: dict, fix: str) -> None:
    """A board with controlled-impedance nets is ordered with impedance control
    on, on the stackup its widths were solved on (#1613)."""
    wrong = orderchecks.quote_mismatches(need, pparam)
    if wrong:
        raise ApiRefused("STACKUP MISMATCH: the quote does not order the "
                         "board's impedance: " + "; ".join(wrong) + f" - {fix}")


def _check_quote_board(man: dict, q: dict) -> None:
    """Create sends the quote's pcbParam verbatim, and that file was priced
    earlier: it must still order the laminate, castellation and fab parameters
    the board asks for, on every package, governed or not. The remark is what tells JLC which laminate: RO4350B and PTFE share a
    plateType. A field the file doesn't carry refuses: every real quote does."""
    spec = man["spec_snapshot"]
    pparam = (q.get("calculate_request") or {}).get("pcbParam") or {}
    material = spec.get("material") or fabmaterial.FR4
    mrow = fabmaterial.row(material)
    want_plate = int(mrow["plate_type"])
    if pparam.get("plateType") != want_plate:
        raise ApiRefused(
            f"the quote does not order the board's laminate (plateType "
            f"{pparam.get('plateType')!r}; {material} needs {want_plate!r}) - "
            "re-run --api to re-quote")
    remark = str(pparam.get("orderDetailsRemark") or "")
    quoted = next((part for part in remark.split("; ")
                   if part.startswith("Material: ")), "")
    want_line = ("" if material == fabmaterial.FR4
                 else f"Material: {mrow.get('label', material)}")
    if quoted != want_line:
        raise ApiRefused(
            f"the quote does not order the board's laminate (remark {quoted!r}; "
            f"{material} needs {want_line!r}) - re-run --api to re-quote")
    want_holes = 1 if spec.get("castellated_pads") else 0
    if pparam.get("castellatedHoles") != want_holes:
        raise ApiRefused(
            f"the quote does not order the board's edge (castellatedHoles "
            f"{pparam.get('castellatedHoles')!r}; the board has "
            f"{spec.get('castellated_pads') or 0} castellated pad(s), so "
            f"{want_holes!r}) - re-run --api to re-quote")
    gold_finger_field(spec)               # a card's quote was sent as plain
    _refuse_stackup_mismatch(spec.get("impedance"), pparam,
                             "re-run --api to re-quote")
    mismatches = _quote_fab_mismatches(man, q)
    if mismatches:
        raise ApiRefused(
            "the quote does not match the board: " + "; ".join(mismatches)
            + " - fix whichever is wrong, then re-run order_quote and --api "
            "to re-quote")


# How far a quoted number may sit from the board's: order_quote rounds the
# outline to 2 dp and prints copper to a few digits. Thickness is not here: a
# quote states the laminate's nominal (1.52 for RO4350B 60 mil, 1.6 for FR-4,
# +-10 %), so it is held to check_stackup's fabmaterial.THICKNESS_TOLERANCE,
# relative to the larger of the two (#753).
_FAB_TOLERANCE = {"width": 0.011, "length": 0.011,
                  "copperWeight": fabmaterial.COPPER_OZ_TOLERANCE}
# board_init writes this on every board and KiCad keeps it, so on the board it
# is no decision: the finish chosen in quote.json stands. Anything else is one.
_UNDECIDED_FINISHES = ("", "HASL", "HAL SNPB", "NONE", "NOT SPECIFIED")


def _board_side_finish(facts: dict) -> str | None:
    finish = str(facts.get("copper_finish") or "").strip().upper()
    return None if finish in _UNDECIDED_FINISHES else finish


def board_fab_params(pcb: Path, fab_dir: Path) -> dict:
    """What the board says for each pcbParam field, as {field: [value, source]}
    in the order's own units and codes. A field it can't say stays out, and
    fab/manifest.json answers for the layer count alone: it carries no other."""
    import fab_export  # pulls KiCad helpers: only when a board is at hand
    import order_quote  # noqa: PLC0415 - same reason
    out: dict = {}
    pcb = Path(pcb)
    try:
        text = pcb.read_text(encoding="utf-8", errors="replace")
        facts = fabmaterial.board_stackup_facts(pcb)
    except OSError:
        return out
    # copper_layers assumes 2 when the board names none: that isn't the board
    if re.search(r'\(\d+\s+"[^"]+\.Cu"', text):
        out["layer"] = [len(fab_export.copper_layers(pcb)), "its layers block"]
    else:
        try:
            count = json.loads((Path(fab_dir) / "manifest.json")
                               .read_text(encoding="utf-8")).get("layer_count")
        except (OSError, ValueError):
            count = None
        if count:
            out["layer"] = [int(count), "fab/manifest.json layer_count"]
    try:
        width, height, _area = order_quote.board_size(pcb)
        out["width"] = [round(width, 2), "its outline"]
        out["length"] = [round(height, 2), "its outline"]
    except Exception:  # noqa: BLE001 - a board with no outline says nothing
        pass
    general = fabmaterial.board_general_mm(pcb)
    stack = fabmaterial.board_stack_sum_mm(pcb)
    if stack is not None and general is not None and fabmaterial.thickness_gap(
            stack, general) > fabmaterial.THICKNESS_TOLERANCE:
        # The layers are what gets built; check_stackup flags the disagreement.
        out["thickness"] = [stack, "its stackup layer sum"]
    elif general is not None:
        out["thickness"] = [general, "its general thickness"]
    if facts["outer_copper_mm"]:
        out["copperWeight"] = [
            round(facts["outer_copper_mm"] / fabmaterial.MM_PER_OZ, 2),
            "F.Cu in its stackup"]
    else:
        oz, source = derive_copper_oz(Path(fab_dir).parent)
        if oz is not None:
            out["copperWeight"] = [float(oz), f"architecture/stackup.md: {source}"]
    if facts["back_copper_mm"]:
        out["copperWeightBack"] = [
            round(facts["back_copper_mm"] / fabmaterial.MM_PER_OZ, 2),
            "B.Cu in its stackup"]
    finish = _board_side_finish(facts)
    if finish:
        out["surfaceFinish"] = [SURFACE_FINISH_CODE.get(finish),
                                f"its copper_finish {finish}"]
    color = str(facts.get("mask_color") or "").strip().lower()
    if color in PCB_COLOR_CODE:
        out["pcbColor"] = [PCB_COLOR_CODE[color], f"its F.Mask colour {color}"]
    return out


def _quote_fab_mismatches(man: dict, q: dict) -> list[str]:
    """Each pcbParam field that differs from the board, or that either side
    can't say. Finish and mask colour are the human's choice in quote.json
    unless the board decides them, and copper unless the board or stackup.md
    does; a recorded --copper-oz stays the waiver it is on an ungoverned
    package, for the weight it recorded. copperWeight is one value for both
    outer layers, so it must hold for F.Cu and B.Cu alike; a manifest written
    before B.Cu was recorded is judged on F.Cu."""
    spec = man["spec_snapshot"]
    pparam = (q.get("calculate_request") or {}).get("pcbParam") or {}
    board = dict(man.get("board_fab") or {})
    finish = spec.get("surface_finish")
    if "surfaceFinish" not in board and finish:
        board["surfaceFinish"] = [
            SURFACE_FINISH_CODE.get(str(finish).upper()), f"quote.json {finish}"]
    color = spec.get("solder_mask_color")
    if "pcbColor" not in board and color:
        board["pcbColor"] = [
            PCB_COLOR_CODE.get(str(color).lower()), f"quote.json {color}"]
    if "copperWeight" not in board and spec.get("copper_weight_oz"):
        board["copperWeight"] = [float(spec["copper_weight_oz"]),
                                 "quote.json copper_weight_oz"]
    governed = (man.get("release") or {}).get("governed")
    out = []
    for field in ("layer", "width", "length", "thickness", "copperWeight",
                  "surfaceFinish", "pcbColor"):
        got = pparam.get(field)
        want, source = board.get(field) or [None, "no source"]
        if want is None:
            out.append(f"{field}: quote {got!r}, board not stated ({source})")
            continue
        tol = _FAB_TOLERANCE.get(field, 0)
        back, back_source = (board.get("copperWeightBack") or [want, source]) \
            if field == "copperWeight" else (want, source)
        differ = field == "copperWeight" and abs(back - float(want)) > tol
        try:
            if field == "thickness":
                same = fabmaterial.thickness_gap(
                    float(got), float(want)) <= fabmaterial.THICKNESS_TOLERANCE
            else:
                same = abs(float(got) - float(want)) <= tol \
                    and abs(float(got) - float(back)) <= tol
        except (TypeError, ValueError):
            same = False
        if field == "copperWeight" and not same and not governed \
                and "human override" in str(q.get("copper_weight_source")):
            try:
                same = float(q.get("copper_weight_oz")) == float(got)
            except (TypeError, ValueError):
                same = False
        if not same and differ:
            out.append(f"{field}: quote {got!r}, but one weight can't order "
                       f"both: board {want:g} oz ({source}), {back:g} oz "
                       f"({back_source})")
        elif not same:
            out.append(f"{field}: quote {got!r}, board {want:g} ({source})")
    return out


def _check_quote_vias(man: dict, q: dict) -> None:
    """Create sends the quote's pcbParam verbatim, and that file was priced
    earlier: it must still order the vias the board asks for."""
    _refuse_via_problems(man)
    covering, line = via_order_fields(man["spec_snapshot"])
    pparam = (q.get("calculate_request") or {}).get("pcbParam") or {}
    remark = str(pparam.get("orderDetailsRemark") or "")
    at = remark.find(_VIA_REMARK_PREFIX)
    quoted_line = remark[at:] if at >= 0 else ""
    if pparam.get("viaCovering") != covering or quoted_line != line:
        raise ApiRefused(
            "the quote does not order the board's vias (viaCovering "
            f"{pparam.get('viaCovering')!r}, remark {quoted_line!r}; the board "
            f"needs viaCovering {covering!r}, remark {line!r}) - re-run --api "
            "to re-quote")


def _api_quote(session, man: dict, fab_dir: Path, prior_steps=None,
               country: str | None = None,
               ship_method: str | None = None,
               copper_oz: float | None = None) -> str:
    """uploadGerber -> audit -> calculate -> fab/api_quote.json. NEVER calls
    create. Returns the verdict recorded in man['api']."""
    problems = _package_problems(man)
    if problems:
        # never price (let alone create) an order the board doesn't ask for
        raise ApiRefused("; ".join(problems))
    _refuse_via_problems(man)
    zip_info = man["artifacts"].get("gerber_zip")
    if not zip_info:
        man["api"].update({"verdict": "skipped",
                           "note": "gerber zip missing - run fab_export "
                                   "first; API quote skipped"})
        return "skipped"

    # copper weight: on a governed workspace the ATTESTED manufacturing
    # options are law (U5/C1 - the pd-trigger 1 oz case: a human override
    # that contradicts the attested value REFUSES instead of waiving);
    # ungoverned: explicit human override > spec > stackup.md; a note
    # mismatch refuses BEFORE any network traffic unless the override
    # waives it
    spec = _merged_spec(man)
    attested = ((man.get("release") or {}).get("manufacturing")
                if (man.get("release") or {}).get("valid") else None)
    if attested is not None:
        att_oz = attested.get("copper_weight_oz")
        if att_oz is None:
            raise ApiRefused("attestation carries no copper_weight_oz - "
                             "re-run attest.py build")
        if copper_oz is not None and float(copper_oz) != float(att_oz):
            raise ApiRefused(
                f"--copper-oz {float(copper_oz):g} contradicts the ATTESTED "
                f"copper weight {float(att_oz):g} - a manufacturing-option "
                "override invalidates the release (the pd-trigger 1 oz "
                "case). Change architecture/stackup.md and re-attest "
                "instead of overriding at order time")
        if spec.get("copper_weight_oz") \
                and float(spec["copper_weight_oz"]) != float(att_oz):
            raise ApiRefused(
                f"quote spec copper_weight_oz {spec['copper_weight_oz']!r} "
                f"contradicts the attested {float(att_oz):g} - regenerate "
                "the quote or re-attest so they agree")
        # attested options are FORCED into the priced spec, not merely
        # cross-checked: a spec that simply OMITS a value must not fall
        # back to a build_pcb_param default different from the attested
        # one (U5 review: 'None-attested disables guard' - and its dual,
        # None-spec dodges the check)
        for key in ("layers", "thickness_mm", "surface_finish",
                    "solder_mask_color", "inner_copper_weight_oz",
                    "material"):
            av, sv = attested.get(key), spec.get(key)
            if av is None:
                continue
            if sv is not None and str(sv) != str(av):
                raise ApiRefused(
                    f"quote spec {key} {sv!r} contradicts the attested "
                    f"{av!r} - manufacturing options come from the "
                    "attestation only")
            spec[key] = av
        oz, oz_source = float(att_oz), "release attestation"
        spec["copper_weight_oz"] = oz
        _check_oz_mentions(man, prior_steps, oz, waived=False)
    else:
        if copper_oz is not None:
            oz, oz_source = float(copper_oz), "human override (--copper-oz)"
            spec["copper_weight_oz"] = oz
        elif spec.get("copper_weight_oz"):
            oz, oz_source = float(spec["copper_weight_oz"]), "spec snapshot"
        else:
            oz, oz_source = derive_copper_oz(fab_dir.parent)
            if oz is None:
                # never guess a board-killer parameter
                raise ApiRefused(
                    f"copper weight cannot be derived: {oz_source}. Fix the "
                    "`Chosen` section of architecture/stackup.md (name a "
                    "stackup from reference/stackups.yaml, or carry an "
                    "explicit id marker like JLC2313_1.6_2oz) or pass "
                    "--copper-oz")
            spec["copper_weight_oz"] = oz
        _check_oz_mentions(man, prior_steps, oz, waived=copper_oz is not None)
    pcb_param = build_pcb_param(spec)
    # an attested option (inner copper) can still contradict the stackup
    _refuse_stackup_mismatch(spec.get("impedance"), pcb_param,
                             "make the attested options and the Chosen "
                             "stackup agree")

    if (man["api"].get("file_key")
            and man["api"].get("file_key_sha256") == zip_info["sha256"]):
        # same bytes already uploaded: reuse the key - also keeps JLC's
        # async DFM-audit clock running instead of restarting it every run
        file_key = man["api"]["file_key"]
    else:
        up = session.upload_gerber(zip_info["path"])
        cls = jlcapi.classify(up)
        if cls != "ok":
            _record_api_failure(man, cls, up)
            if cls == "scope_pending":
                _scope_note(man)
            return cls
        file_key = jlcapi.extract_file_key(up)
        if not file_key:
            man["api"].update({"verdict": "error",
                               "note": "uploadGerber succeeded but returned "
                                       f"no fileKey (data={up.get('data')!r})"
                               })
            return "error"
        # record immediately: a later run can reuse the key even if the
        # next calls fail on scope
        man["api"]["file_key"] = file_key
        man["api"]["file_key_sha256"] = zip_info["sha256"]

    aud = session.audit(file_key)
    aud_cls = jlcapi.classify(aud)
    attempts = 1
    for delay in AUDIT_POLL_DELAYS_S:
        if aud_cls == "scope_pending" \
                or aud.get("code") != AUDIT_PENDING_CODE:
            break
        _sleep(delay)
        aud = session.audit(file_key)
        aud_cls = jlcapi.classify(aud)
        attempts += 1
    if aud_cls == "scope_pending":
        _record_api_failure(man, aud_cls, aud)
        _scope_note(man)
        return aud_cls
    audit_summary = {"ok": aud.get("ok"), "code": aud.get("code"),
                     "message": aud.get("message"), "data": aud.get("data"),
                     "attempts": attempts}
    if aud.get("code") == AUDIT_PENDING_CODE:
        # JLC's DFM is still running; the quote proceeds and a later --api
        # run re-polls (the fileKey is reused while the zip is unchanged)
        audit_summary["pending"] = True

    calc_request = {"orderType": 1, "fileKey": file_key,
                    # required by the calculate table; value verbatim from
                    # the documented request example
                    "achieveDate": 120,
                    "pcbParam": pcb_param}
    if country:
        # country code per the doc table (e.g. "US", "NL") - without it
        # calculate returns no shipList, so the grand-total token could
        # not attest freight
        calc_request["country"] = country
    calc = session.calculate(calc_request)
    cls = jlcapi.classify(calc)
    if cls != "ok":
        _record_api_failure(man, cls, calc)
        if cls == "scope_pending":
            _scope_note(man)
        return cls
    data = calc.get("data") if isinstance(calc.get("data"), dict) else {}
    real_price = data.get("priceWithoutFreight")
    # like-for-like H5 comparison: the Open API prices bare PCBs ONLY (no
    # assembly surface exists), so an assembly-inclusive quote row must
    # contribute its PCB sub-total, never PCB+assembly - comparing the
    # combined total against the API's PCB price told the human the wrong
    # DIRECTION of error on both credentialed runs.
    sel = man["quote"].get("selected") or {}
    if "assembly" in sel:
        estimate = (sel.get("pcb") or {}).get("total")
        estimate_scope = "pcb_only"
        estimate_assembly_excluded = (sel.get("assembly") or {}).get("total")
    else:
        estimate = sel.get("total")
        estimate_scope = "total"
        estimate_assembly_excluded = None
    ship_list = data.get("shipList")
    shipping_method = None
    shipping_cost = None
    if isinstance(ship_list, list) and ship_list \
            and isinstance(ship_list[0], dict):
        chosen = ship_list[0]
        if ship_method:
            want = ship_method.strip().lower()
            chosen = next(
                (s for s in ship_list if isinstance(s, dict)
                 and (str(s.get("options", "")).lower() == want
                      or str(s.get("showOptions", "")).lower() == want)),
                None)
            if chosen is None:
                names = ", ".join(
                    f"{s.get('showOptions')} ({s.get('options')})"
                    for s in ship_list if isinstance(s, dict))
                raise ApiRefused(
                    f"--ship-method {ship_method!r} is not in the quoted "
                    f"shipList; available: {names}")
        shipping_method = chosen.get("options")
        shipping_cost = _to_num(chosen.get("cost"))
    # the confirm token attests the GRAND total (pcb + selected freight) so
    # freight cannot ride outside the human's attestation
    rp = _to_num(real_price)
    grand_total = (round(rp + (shipping_cost or 0.0), 2)
                   if rp is not None else None)

    api_quote = {
        "script": "order_submit",
        "kind": "api_quote",
        "status": "pass",
        "board": Path(man["board"]).stem,
        "qty": man["spec_snapshot"].get("qty"),
        "fetched_at": _dt.datetime.now().astimezone()
        .isoformat(timespec="seconds"),
        "file_key": file_key,
        "gerber_sha256": zip_info["sha256"],   # exact file identity (advisory)
        # binds any create to this DESIGN: a re-export of the same board
        # changes the file sha and must not invalidate an approved quote
        "design_sha256": zip_info["design_sha256"],
        "country": country,
        "real_price": real_price,
        "estimate": estimate,
        "estimate_scope": estimate_scope,
        "estimate_assembly_excluded": estimate_assembly_excluded,
        "estimate_note": man["quote"].get("estimate_note"),
        "estimate_source": man["quote"].get("source"),
        "copper_weight_oz": oz,
        "copper_weight_source": oz_source,
        "audit": audit_summary,
        "pcb_cost_info": data.get("pcbCostInfo"),
        "ship_list": ship_list,
        "shipping_method": shipping_method,    # first shipList option; REVIEW
        "shipping_cost": shipping_cost,
        "grand_total": grand_total,            # real_price + freight
        "achieve_date_list": data.get("achieveDateList"),
        "order_total_weight": data.get("orderTotalWeight"),
        "calculate_request": calc_request,
        "trace_id": calc.get("trace_id"),
        "confirm_format": "<board> <qty>pcs <grand_total>",
    }
    out = fab_dir / "api_quote.json"
    safelib.atomic_write_json(out, api_quote)

    if estimate_scope == "pcb_only":
        est_txt = (f"our PCB-only estimate {estimate}; assembly estimated "
                   f"separately at {estimate_assembly_excluded} - the Open "
                   "API prices bare PCBs only")
    else:
        est_txt = f"our estimate {estimate}"
    man["api"].update({
        "verdict": "ok",
        "quote_real": real_price,
        "api_quote_json": str(out),
        "note": f"API quote fetched: grand total {grand_total} "
                f"({real_price} pcb + {shipping_cost} freight) vs {est_txt}",
    })
    man["api"].pop("quote_stale", None)        # this quote is fresh
    man["human_steps"].insert(-1, (
        f"API quote in {out}: REAL grand total {grand_total} ({real_price} "
        f"pcb + {shipping_cost} freight via {shipping_method}; {est_txt}) "
        "- review shipList/achieveDateList/audit findings "
        "before any create."))
    return "ok"


def _load_fresh_quote(path: Path) -> dict:
    try:
        q = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApiRefused(f"cannot read api quote {path}: {exc}") from exc
    for key in ("board", "qty", "real_price", "grand_total", "file_key",
                "gerber_sha256", "design_sha256", "calculate_request",
                "fetched_at"):
        if q.get(key) in (None, ""):
            raise ApiRefused(f"api quote {path} lacks {key} - re-run --api")
    try:
        fetched = _dt.datetime.fromisoformat(q["fetched_at"])
    except (TypeError, ValueError) as exc:
        raise ApiRefused(f"api quote fetched_at unparseable "
                         f"({q['fetched_at']!r}): {exc}") from exc
    now = _dt.datetime.now(fetched.tzinfo)
    age_s = (now - fetched).total_seconds()
    if age_s < -API_QUOTE_MAX_SKEW_S:
        raise ApiRefused(f"api quote fetched_at is {-age_s:.0f} s in the "
                         "FUTURE - clock skew; fix the clock and re-run "
                         "--api")
    if age_s > API_QUOTE_MAX_AGE_H * 3600.0:
        raise ApiRefused(f"api quote is {age_s / 3600.0:.1f} h old (max "
                         f"{API_QUOTE_MAX_AGE_H:.0f} h) - prices move; "
                         "re-run --api for a fresh quote")
    return q


# create_attempt states: only these prove no order is in doubt (created is
# additionally caught by the created-latch); every other value refuses.
UNAMBIGUOUS_ATTEMPT_STATES = frozenset((
    "created", "failed:bad_signature", "failed:scope_pending",
    "failed:ip_blocked", "failed:rate_limited"))
AMBIGUOUS_ATTEMPT_STATES = frozenset((
    "in_flight", "failed:unknown_error", "failed:error"))


def _api_create(session, man: dict, quote_file: Path, confirm: str,
                ship_json: Path | None,
                canonical: Path | None = None,
                journal: Path | None = None) -> str:
    """REAL MONEY. The only caller of session.create_order, reachable only
    past the created-latch, the ambiguous-attempt block, an order-ready
    manifest, a fresh quote file, the gerber sha binding, the board binding,
    the freight attestation, the qty cross-check and an exactly-matching
    grand-total confirm token."""
    # created-latch: one recorded order per workspace, period. Armed by
    # recorded API ids, a prior "created" verdict (a create that returned ok
    # without ids must still latch, round-3 S-2 defense-in-depth), OR a
    # recorded order_number - a WEB order registered via --order-number is an
    # order too, and API-buying the same board again is the double-buy.
    prior_order = man["api"].get("order") or {}
    if (prior_order.get("batchNum") or prior_order.get("orderId")
            or man["api"].get("verdict") == "created"
            or man.get("order_number")):
        raise ApiRefused(
            f"an order is already recorded for this workspace (api batchNum "
            f"{prior_order.get('batchNum')}, orderId "
            f"{prior_order.get('orderId')}, order_number "
            f"{man.get('order_number')}) - refusing to create again. To "
            "intentionally reorder, manually clear the api.order block AND "
            "the top-level order_number from fab/order.json first")

    # ambiguous-attempt block: a prior create that is still in_flight (crash
    # or transport failure mid-create) or failed ambiguously (unknown_error /
    # error: JLC answered but nothing says whether an order landed, and no
    # order list/search endpoint exists to ask) MUST NOT be retried
    # mechanically - that is the exact case that buys a board twice.
    # Clean pre-transport refusals never write an attempt record, and
    # unambiguous rejections (bad_signature/scope_pending/ip_blocked/
    # rate_limited: the order definitely did not land) do not block a retry.
    # A WHITELIST, not a blacklist: a record with a missing or unrecognised
    # state (hand-edited, truncated, written by a newer/older script) says
    # nothing about whether an order landed, so it refuses like in_flight.
    has_attempt = man["api"].get("create_attempt") is not None
    attempt = man["api"].get("create_attempt") or {}
    raw_state = attempt.get("state")
    astate = raw_state if isinstance(raw_state, str) else ""
    if has_attempt and astate not in UNAMBIGUOUS_ATTEMPT_STATES \
            and astate not in AMBIGUOUS_ATTEMPT_STATES:
        raise ApiRefused(
            f"a prior create attempt (at {attempt.get('at')}, grand_total "
            f"{attempt.get('grand_total')}) has a missing or unrecognised "
            f"state {raw_state!r} - refusing, because only "
            f"{sorted(UNAMBIGUOUS_ATTEMPT_STATES)} prove no order is in "
            "doubt. Verify orders + balance in the JLCPCB web portal FIRST; "
            "only after confirming no order landed, manually remove the "
            "api.create_attempt block from fab/order.json")
    if has_attempt and astate in AMBIGUOUS_ATTEMPT_STATES:
        raise ApiRefused(
            f"a prior create attempt (at {attempt.get('at')}, grand_total "
            f"{attempt.get('grand_total')}) ended ambiguously (state "
            f"{astate!r}) - an order MAY exist server-side and the API has "
            "no order list/search endpoint to check. Verify orders + balance "
            "in the JLCPCB web portal FIRST; only after confirming no order "
            "landed, manually remove the api.create_attempt block from "
            "fab/order.json to clear this refusal")

    # order-readiness: the manifest is the one verdict on the package, and this
    # is the one place money follows it. Before anything is armed, so a refused
    # create leaves no attempt record and a fixed package can go.
    reasons = order_readiness(man)
    if reasons:
        raise ApiRefused("the package is not order-ready: "
                         + "; ".join(reasons))

    q = _load_fresh_quote(quote_file)

    # layer guard: 4+ layer create is refused by JLC itself with an
    # unclassifiable code 2, and an ambiguous create is unobservable (no
    # order list/search endpoint exists) - so never send one.
    param_layers = (q["calculate_request"].get("pcbParam") or {}).get("layer")
    layers = param_layers or _merged_spec(man).get("layers")
    if layers and int(layers) > API_CREATE_MAX_LAYERS:
        raise ApiRefused(
            f"{int(layers)}-layer boards cannot be ordered through the Open "
            "API: pcb/create returns HTTP 200 {code 2, unknown_error} for "
            "every 4-layer payload (three live attempts, 2026-07-30) while "
            "the identical 2-layer payload succeeds, and there is no "
            "order list/search endpoint to tell you afterwards whether an "
            "ambiguous create landed. Order this board through the web cart "
            f"({JLC_QUOTE_URL}) with the same gerber zip - the API quote in "
            "this workspace is still the price reference - and record the "
            "web order number with --order-number")

    # design binding: the board on disk must be the BOARD that was quoted.
    # Bound to the normalized design hash, NOT the file sha: KiCad stamps a
    # creation timestamp into every gerber, so a re-export of an unchanged
    # board changes the sha and used to self-invalidate an approved quote
    # (LEARNINGS 2026-07-30 [fab_export][order_submit][jlcapi]).
    zip_info = man["artifacts"].get("gerber_zip")
    if not zip_info:
        raise ApiRefused("gerber zip missing from the fab dir - cannot bind "
                         "the create to the quoted gerbers")
    if zip_info["design_sha256"] != q["design_sha256"]:
        raise ApiRefused(
            "the design changed since the quote (design hash mismatch: quote "
            f"{q['design_sha256'][:12]}.. vs current "
            f"{zip_info['design_sha256'][:12]}..; this ignores export "
            "timestamps, so the copper really differs) - re-run --api to "
            "re-quote the new gerbers")
    _check_quote_vias(man, q)
    _check_quote_board(man, q)

    # U5 (codex C1): on a governed workspace the create must also match the
    # ATTESTED package + manufacturing options - the quote binding alone
    # would let an attestation-invalidating re-quote slip through.
    release = man.get("release") or {}
    if release.get("governed"):
        if not release.get("valid"):
            raise ApiRefused(
                "release attestation missing or invalid - run attest.py "
                "build (problems: "
                + "; ".join((release.get("problems") or ["unknown"])[:6])
                + ")")
        att_design = release.get("fab_design_sha256")
        if att_design and zip_info["design_sha256"] != att_design:
            raise ApiRefused(
                "the package on disk is not the ATTESTED design (design "
                f"hash {zip_info['design_sha256'][:12]}.. vs attested "
                f"{att_design[:12]}..) - re-run attest.py build after "
                "regenerating the fab package")
        # check the PAYLOAD's pcbParam - the fields JLC actually receives -
        # not the quote file's advisory top-level copy (U5 review: 'only
        # copper checked, wrong field'). Every attested option must match
        # what is about to be fabricated.
        att_man = release.get("manufacturing") or {}
        pparam = q["calculate_request"].get("pcbParam") or {}
        checks = []
        if att_man.get("copper_weight_oz") is not None:
            checks.append(("copperWeight",
                           "%g" % float(att_man["copper_weight_oz"]),
                           str(pparam.get("copperWeight"))))
        if att_man.get("inner_copper_weight_oz") is not None \
                and "insideCuprumThickness" in pparam:
            checks.append(("insideCuprumThickness",
                           "%g" % float(att_man["inner_copper_weight_oz"]),
                           str(pparam.get("insideCuprumThickness"))))
        if att_man.get("layers") is not None:
            checks.append(("layer", int(att_man["layers"]),
                           pparam.get("layer")))
        if att_man.get("thickness_mm") is not None:
            checks.append(("thickness", float(att_man["thickness_mm"]),
                           _to_num(pparam.get("thickness"))))
        if att_man.get("surface_finish") is not None:
            checks.append((
                "surfaceFinish",
                SURFACE_FINISH_CODE.get(
                    str(att_man["surface_finish"]).upper(), 1),
                pparam.get("surfaceFinish")))
        if att_man.get("solder_mask_color") is not None:
            checks.append((
                "pcbColor",
                PCB_COLOR_CODE.get(
                    str(att_man["solder_mask_color"]).lower(), 0),
                pparam.get("pcbColor")))
        for field, want, got in checks:
            if got != want:
                raise ApiRefused(
                    f"create payload pcbParam.{field} is {got!r} but the "
                    f"attestation binds {want!r} - a manufacturing-option "
                    "override invalidates the release; re-quote after "
                    "re-attesting")

    # freight attestation: the shipping method must be one of the QUOTED
    # options, its recorded cost must match that option, and the grand
    # total the token attests must equal real_price + that freight
    method = q.get("shipping_method")
    freight = _to_num(q.get("shipping_cost")) or 0.0
    if method is not None:
        ship_list = q.get("ship_list") if isinstance(q.get("ship_list"),
                                                     list) else []
        quoted = {s.get("options"): _to_num(s.get("cost"))
                  for s in ship_list if isinstance(s, dict)}
        if method not in quoted:
            raise ApiRefused(
                f"shipping_method {method!r} is not among the quoted "
                f"shipList options {sorted(k for k in quoted if k)} - "
                "re-run --api and choose a quoted option")
        if quoted[method] is None or abs(quoted[method] - freight) > 0.005:
            raise ApiRefused(
                f"shipList cost for {method!r} ({quoted[method]!r}) does "
                f"not match the attested freight ({q.get('shipping_cost')!r})"
                " - the quote record drifted; re-run --api")
    rp = _to_num(q.get("real_price"))
    gt = _to_num(q.get("grand_total"))
    if rp is None or gt is None or abs(rp + freight - gt) > 0.005:
        raise ApiRefused(
            "grand_total does not equal real_price + freight in the api "
            "quote - inconsistent record; re-run --api")

    # the attested qty must equal the qty the calculate request priced
    param_qty = (q["calculate_request"].get("pcbParam") or {}).get("qty")
    if param_qty is None or int(param_qty) != int(q["qty"]):
        raise ApiRefused(
            f"attested qty {q['qty']} does not match the calculated "
            f"pcbParam.qty {param_qty!r} - inconsistent quote record; "
            "re-run --api")

    expected = f"{q['board']} {q['qty']}pcs {_num_str(q['grand_total'])}"
    if (confirm or "").strip() != expected:
        raise ApiRefused(
            'confirm token does not match the quote - pass --confirm '
            '"<board> <qty>pcs <grand_total>" using the exact board, qty '
            f"and grand_total (pcb + freight) recorded in {quote_file}")

    payload = {"orderType": 1, "fileKey": q["file_key"],
               "pcbParam": q["calculate_request"].get("pcbParam")}
    if q.get("shipping_method"):
        payload["shippingMethod"] = q["shipping_method"]
    if ship_json:
        try:
            extra = json.loads(Path(ship_json).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ApiRefused(f"cannot read --ship-json: {exc}") from exc
        if not isinstance(extra, dict):
            raise ApiRefused("--ship-json must contain a JSON object")
        offenders = sorted(set(extra) - SHIP_JSON_KEYS)
        if offenders:
            raise ApiRefused(
                f"--ship-json contains non-shipping keys {offenders} - "
                f"allowed keys: {sorted(SHIP_JSON_KEYS)}; quote-bound "
                "fields (fileKey/pcbParam/orderType/...) are not "
                "overridable")
        payload.update(extra)

    # PRE-ARM the attempt record ON DISK before any money can move: if the
    # process dies (or the transport fails) mid-create, the next --api-create
    # finds state "in_flight" and refuses until a human checks the portal.
    # This is the fail-safe direction - a stale in_flight record after a
    # success also refuses, which a portal check clears.
    attempt = {"at": _dt.datetime.now().astimezone()
               .isoformat(timespec="seconds"),
               "state": "in_flight", "grand_total": q["grand_total"],
               "pid": os.getpid()}
    man["api"]["create_attempt"] = attempt
    if canonical is None:
        # fallback: derive the canonical fab/order.json from the gerber zip
        canonical = Path(zip_info["path"]).parent / "order.json"
    if journal is None:
        journal = canonical.parent / JOURNAL_NAME
    safelib.append_journal(journal, {
        "event": "in_flight", "grand_total": q["grand_total"],
        "board": man.get("board"), "qty": q.get("qty")})
    safelib.atomic_write_json(canonical, man)   # fsync'd, unique temp
    safelib.fault("order.pre_armed", canonical=canonical)

    resp = session.create_order(payload)
    cls = jlcapi.classify(resp)
    attempt["state"] = "created" if cls == "ok" else f"failed:{cls}"
    if cls != "ok":
        _record_api_failure(man, cls, resp)
        safelib.append_journal(journal, {
            "event": f"failed:{cls}", "message": resp.get("message"),
            "trace_id": resp.get("trace_id")})
        raise ApiRefused(f"create rejected ({cls}): {resp.get('message')}",
                         recorded=True)
    data = resp.get("data") if isinstance(resp.get("data"), dict) else {}
    order = {"orderId": data.get("orderId"), "batchNum": data.get("batchNum"),
             "orderType": data.get("orderType"),
             "orderDate": data.get("orderDate")}
    man["api"].update({"verdict": "created", "order": order,
                       "note": "REAL ORDER PLACED via pcb/create - payment/"
                               "balance mechanics unverified, check the "
                               "JLCPCB portal"})
    if order.get("batchNum"):
        man["order_number"] = str(order["batchNum"])
    safelib.append_journal(journal, {
        "event": "created", "orderId": order.get("orderId"),
        "batchNum": order.get("batchNum"), "trace_id": resp.get("trace_id")})
    if not (order.get("orderId") or order.get("batchNum")):
        man["human_steps"].insert(0, (
            "WARNING: pcb/create returned ok WITHOUT orderId/batchNum - an "
            "order may exist server-side. Check the JLCPCB portal before ANY "
            "retry; the created-latch stays armed."))
    man["human_steps"].insert(0, (
        f"API order created: orderId {order.get('orderId')}, batchNum "
        f"{order.get('batchNum')}. Poll with order_track.py --workspace "
        "<ws>; verify payment state in the JLCPCB portal (may auto-deduct "
        "JLC Balance)."))
    return "created"


def _merged_spec(man: dict) -> dict:
    return {k: v for k, v in man["spec_snapshot"].items() if v is not None}


# --------------------------------------------------------------- release (U5)

def upkeep_problems(fab_dir: Path) -> list[str]:
    """Why the run-closing upkeep record keeps this package from ordering.

    Only a governed workspace (state.json beside the fab dir) created on or
    after UPKEEP_SINCE is held to it. The check is upkeep.py's own, offline
    (refs by form; the full run already looked them up): a missing or failing
    record is a reason, and so is a check that could not run."""
    ws = Path(fab_dir).resolve().parent
    try:
        st = json.loads((ws / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []          # release_governance already refuses this one
    hist = st.get("history") if isinstance(st, dict) else None
    created = (st.get("created") if isinstance(st, dict) else None) or (
        hist[0].get("ts") if isinstance(hist, list) and hist
        and isinstance(hist[0], dict) else None)
    if not isinstance(created, str) or created[:10] < UPKEEP_SINCE:
        return []
    try:
        import upkeep
        res, rc = upkeep.do_check(ws, offline=True)
    except Exception as exc:  # noqa: BLE001 - fail closed on a money path
        return [f"UPKEEP UNCHECKED: {type(exc).__name__}: {exc}"]
    if rc == 0:
        return []
    label = "MISSING" if res.get("status") == "missing" else "INCOMPLETE"
    return [f"UPKEEP {label}: {'; '.join(res.get('problems') or [])} - "
            "do the run-closing upkeep step (reference/upkeep.md) until "
            f"`scripts/upkeep.py check --workspace {ws}` passes"]


def picture_problems(fab_dir: Path, pcb: Path | None = None) -> list[str]:
    """Why the person's look at the routed board (stop 4) keeps this package
    from ordering. Unreadable is a reason, and so is ordering from a `pcb`
    whose content isn't the workspace board they were shown."""
    ws = Path(fab_dir).resolve().parent
    try:
        import stoplib
        st = json.loads((ws / "state.json").read_text(encoding="utf-8"))
        stop = stoplib.standing(ws, st, "4")
        seen = stoplib.board_path(ws, st)
        if pcb and Path(pcb).is_file() \
                and Path(pcb).read_bytes() != seen.read_bytes():
            return [f"LAYOUT NOT SEEN: --pcb {pcb} is not the board the person "
                    f"was shown ({seen})"]
    except Exception as exc:  # noqa: BLE001 - fail closed on a money path
        return [f"LAYOUT NOT SEEN: could not check ({type(exc).__name__}: "
                f"{exc})"]
    return [] if stop["ok"] else [f"LAYOUT NOT SEEN: {stop['why']}"]


def release_governance(fab_dir: Path) -> dict:
    """Codex C1: order-shaped code consumes ONLY the release attestation.

    A fab dir sitting in a stateful workspace (state.json beside it) is
    GOVERNED: ordering requires <ws>/fab/attestation.json to verify VALID
    (releaselib), and the attested manufacturing options become law for the
    API legs. A bare fab dir (no state.json) is ungoverned - the legacy
    manifest flow still works, flagged in the manifest, because there is no
    recorded state to attest against."""
    ws = Path(fab_dir).resolve().parent
    if not (ws / "state.json").is_file():
        # deliberate escape hatch for EXTERNAL one-off packages only (there
        # is no recorded state to attest against). A pipeline board escaped
        # here would show release.governed=false + the human_steps warning -
        # the human's tell that provenance was severed.
        return {"governed": False, "attested": False, "valid": False,
                "note": "no state.json beside the fab dir - ungoverned "
                        "package; pipeline workspaces are always governed"}
    try:
        v = releaselib.verify(ws)
    except Exception as exc:  # noqa: BLE001 - conservative: unverifiable
        return {"governed": True, "attested": False, "valid": False,
                "problems": [f"attestation unverifiable: "
                             f"{type(exc).__name__}: {exc}"]}
    out = {"governed": True, "attested": v.get("attested", False),
           "valid": bool(v.get("valid")),
           "problems": v.get("problems") or []}
    att = releaselib.load_attestation(ws)
    if att:
        out["attestation_sha256"] = att.get("attestation_sha256")
        out["manufacturing"] = att.get("manufacturing")
        out["fab_design_sha256"] = ((att.get("fab") or {})
                                    .get("gerber_zip") or {}).get(
                                        "design_sha256")
    try:
        out["disposition"] = releaselib.disposition(ws)["disposition"]
    except Exception:  # noqa: BLE001 - advisory field
        pass
    return out


def _load_prior_manifest(out_path: Path) -> dict | None:
    """Prior canonical manifest, or None when the file does NOT exist.

    A PRESENT-but-unparsable order.json raises: the created-latch and the
    ambiguous-attempt block live in this file, so treating corruption as
    'no prior order' would disarm the double-buy protections exactly when
    the record is least trustworthy (U5 adversarial review). Fail closed -
    a human repairs or intentionally removes the file first."""
    if not out_path.exists():
        return None
    try:
        prior = json.loads(out_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApiRefused(
            f"canonical {out_path} exists but is unreadable ({exc}) - it "
            "carries the created-latch, so refusing to proceed; repair or "
            "deliberately remove the file first") from exc
    if not isinstance(prior, dict):
        raise ApiRefused(
            f"canonical {out_path} is not a JSON object - it carries the "
            "created-latch, so refusing to proceed; repair the file first")
    # U12: a parsable file with the wrong SHAPE is just as untrustworthy -
    # a truncated/hand-edited latch is refused, never coerced or rewritten
    api = prior.get("api")
    problems = []
    if api is not None and not isinstance(api, dict):
        problems.append("api is not an object")
    else:
        for key in ("order", "create_attempt"):
            if api and key in api and api[key] is not None \
                    and not isinstance(api[key], dict):
                problems.append(f"api.{key} is not an object")
    if "human_steps" in prior and prior["human_steps"] is not None \
            and not isinstance(prior["human_steps"], list):
        problems.append("human_steps is not a list")
    if "order_number" in prior and prior["order_number"] is not None \
            and not isinstance(prior["order_number"], (str, int)):
        problems.append("order_number is not a string")
    if problems:
        raise ApiRefused(
            f"canonical {out_path} is structurally corrupt ("
            + "; ".join(problems) + ") - it carries the created-latch, so "
            "refusing to proceed; a human repairs or deliberately removes "
            "the file first (it is never auto-repaired)")
    return prior


def _merge_prior_api(man: dict, prior: dict | None) -> None:
    """Deep-merge the existing CANONICAL manifest into the fresh one: a
    re-run must never clobber a placed-order record, and hand-written
    human_steps (order-safety evidence like "BOARD-SPECIFIC: 2oz copper
    MUST be selected...") survive every rewrite - only lines this script
    itself generates are rebuilt. Preserved api keys lose only to values
    the CURRENT run's api legs set afterwards (.update())."""
    if not prior:
        return
    prior_api = prior.get("api")
    if isinstance(prior_api, dict):
        for key in ("verdict", "quote_real", "api_quote_json", "order",
                    "file_key", "file_key_sha256", "last_quote_verdict",
                    "last_create_verdict", "quote_stale", "create_attempt"):
            if key in prior_api and key not in man["api"]:
                man["api"][key] = prior_api[key]
    if man.get("order_number") is None and prior.get("order_number"):
        man["order_number"] = prior["order_number"]
    prior_steps = prior.get("human_steps")
    if isinstance(prior_steps, list):
        keep = [s for s in prior_steps if isinstance(s, str)
                and not s.startswith(_GENERATED_STEP_PREFIXES)]
        present = set(man["human_steps"])
        man["human_steps"][:0] = [s for s in keep if s not in present]


# ------------------------------------------------------------------ manifest

def board_via_fill(pcb: Path, fab_dir: Path) -> dict | None:
    """What the board's vias ask of the fab: via_fill "epoxy" or "none",
    filled_vias, via_in_pad_unfilled, via_in_pad_refs. The board file decides;
    without it, fab/manifest.json (fab_export, which has board_digest since
    #694 and via_fill only when non-zero). None when neither can say."""
    if Path(pcb).is_file():
        import fab_export  # pulls KiCad helpers: only when a board is at hand
        try:
            facts = fab_export.via_fill_facts(Path(pcb))
        except Exception:  # noqa: BLE001 - an unreadable board is "unknown"
            return None
        filled = facts["filled_vias"]
        bare = [v for v in facts["in_pad"] if not v["filled"]]
        unfilled = fab_export.count_vias(bare)
        refs = sorted({v["ref"] for v in bare})
    else:
        try:
            fab_man = json.loads((Path(fab_dir) / "manifest.json")
                                 .read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if "board_digest" not in fab_man:
            return None
        block = fab_man.get("via_fill") or {}
        filled = int(block.get("filled_vias") or 0)
        # the manifest counts all in-pad vias: with no fill they are all bare
        unfilled = 0 if filled else int(block.get("in_pad") or 0)
        refs = []
    return {"via_fill": "epoxy" if filled else "none", "filled_vias": filled,
            "via_in_pad_unfilled": unfilled, "via_in_pad_refs": refs}


def run(pcb: Path, fab_dir: Path, quote: Path | None = None,
        qty: int | None = None, use_api: bool = False,
        order_number: str | None = None,
        inventory: Path | None = None) -> dict:
    if not fab_dir.is_dir():
        raise FileNotFoundError(f"fab directory not found: {fab_dir}")
    artifacts, missing = collect_package(fab_dir)

    # the board decides the via process, as for castellation and laminate
    vias = board_via_fill(pcb, fab_dir)
    via_problems = []
    if vias is None:
        via_problems.append(
            f"VIA-FILL UNKNOWN: neither {Path(pcb).name} nor fab/manifest.json "
            "says what the vias need - re-run fab_export on this board")
    quote_row = None
    quote_data = None
    estimate_note = None
    if quote is not None and Path(quote).exists():
        quote_data = json.loads(Path(quote).read_text(encoding="utf-8"))
        rows = quote_data.get("matrix") or []
        if qty is not None:
            matched = [r for r in rows if r.get("qty") == qty]
            if matched:
                rows = matched
            elif rows:
                # never silently substitute another qty's estimate
                estimate_note = f"no matching estimate row (qty {qty})"
                rows = []
        if not rows and estimate_note is None and quote_data.get("cheapest"):
            rows = [quote_data["cheapest"]]
        if rows and vias is not None:
            # order_quote writes via_fill only when it isn't "none"
            matched = [r for r in rows if (r.get("via_fill") or "none")
                       == vias["via_fill"]]
            if matched:
                rows = matched
            else:
                via_problems.append(
                    f"VIA-FILL MISMATCH: the board needs via fill "
                    f"{vias['via_fill']} ({vias['filled_vias']} filled/capped "
                    f"vias) but {Path(quote).name} priced "
                    f"{rows[0].get('via_fill') or 'none'} - re-run order_quote "
                    f"with --via-fill {vias['via_fill']}")
        if rows:
            quote_row = rows[0]

    api_ok, api_note = _api_available()
    release = release_governance(fab_dir)
    if missing:
        status = "incomplete"
    elif release["governed"] and (not release["valid"]
                                  or release.get("disposition") == "blocked"):
        # U5 (codex C1): a governed workspace without a VALID attestation -
        # or with a blocked disposition (hold, ambiguous create, corrupt
        # record) - is not order-ready, no matter how fresh any gate is
        status = "not_order_ready"
    else:
        status = ORDER_READY
    quote_spec = (quote_data or {}).get("spec", {})
    # the board decides; the quote's count only stands in when the board
    # file is not at hand
    n_cast = (castellation.count(pcb) if Path(pcb).is_file()
              else int(quote_spec.get("castellated_pads") or 0))
    # Same rule for the laminate: the board's stackup block decides, and a
    # quote priced on another material (an FR-4 quote for a Rogers board)
    # makes the package not order-ready (SI-09).
    quote_mat = quote_spec.get("material") or fabmaterial.FR4
    board_mat = (fabmaterial.board_family(pcb) if Path(pcb).is_file()
                 else quote_mat)
    material_problems = []
    if quote_data is not None and quote_mat != board_mat:
        material_problems.append(
            f"MATERIAL MISMATCH: the board is built on {board_mat} (its "
            f"stackup block) but {Path(quote).name} was quoted as "
            f"{quote_mat} - re-run order_quote on this board")
    refusal = fabmaterial.not_offered(board_mat)
    if refusal:
        material_problems.append(f"MATERIAL NOT OFFERED: {refusal}")
    # A castellated edge is a yes/no on the order, so the count needn't agree.
    castellation_problems = []
    quote_cast = int(quote_spec.get("castellated_pads") or 0)
    if quote_data is not None and bool(quote_cast) != bool(n_cast):
        castellation_problems.append(
            f"CASTELLATED MISMATCH: the board has {n_cast} castellated pad(s) "
            f"but {Path(quote).name} was quoted with {quote_cast} - re-run "
            "order_quote on this board")
    # Gold fingers are a yes/no on the order too, and the board decides.
    n_fingers = (check_mounting.finger_pads(pcb) if Path(pcb).is_file()
                 else int(quote_spec.get("gold_fingers") or 0))
    finger_problems = []
    quote_fingers = int(quote_spec.get("gold_fingers") or 0)
    if quote_data is not None and bool(quote_fingers) != bool(n_fingers):
        finger_problems.append(
            f"GOLD FINGER MISMATCH: the board has {n_fingers} gold finger "
            f"pad(s) but {Path(quote).name} was quoted with {quote_fingers} - "
            "re-run order_quote on this board")
    # The stand-ins above suit the human package. An API leg can't lean on them:
    # the quote would only be agreeing with itself.
    board_problems = []
    if use_api and not Path(pcb).is_file():
        board_problems.append(
            f"BOARD NOT READ: {pcb} is not a file, so nothing checked the "
            "quote's laminate or castellation against the board - pass the "
            "real --pcb")
    impedance = orderchecks.impedance_need(
        pcb, fab_dir.parent, fabmaterial.row(board_mat),
        quote_spec.get("layers"))
    stackup_problems = impedance.pop("problems")
    if use_api and impedance["unread"]:
        stackup_problems.append(impedance["unread"])
    build_qty = qty or (quote_row or {}).get("qty")
    inventory_problems, inventory_step = orderchecks.check_inventory(
        artifacts.get("bom", {}).get("path"),
        orderchecks.parts_file(fab_dir.parent), inventory, build_qty,
        assembled=quote_spec.get("assembly") is not False)
    upkeep_probs = upkeep_problems(fab_dir) if release["governed"] else []
    picture_probs = picture_problems(fab_dir, pcb) if release["governed"] else []
    if material_problems or via_problems or castellation_problems \
            or finger_problems or board_problems or stackup_problems or inventory_problems \
            or upkeep_probs or picture_probs:
        status = "not_order_ready"

    manifest = {
        "script": "order_submit",
        "status": status,
        "board": pcb.name,
        "generated": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "order_number": order_number,
        "board_fab": (board_fab_params(pcb, fab_dir)
                      if use_api and Path(pcb).is_file() else {}),
        "payment": "HUMAN - this script never submits payment (SPEC P10)",
        "artifacts": artifacts,
        "missing": missing,
        "quote": {
            "selected": quote_row,
            "estimate_note": estimate_note,
            "estimated": bool((quote_data or {}).get("estimated", True)),
            "source": str(quote) if quote else None,
            "authoritative_quote_url": JLC_QUOTE_URL,
        },
        "spec_snapshot": {
            "layers": quote_spec.get("layers"),
            "width_mm": quote_spec.get("width_mm"),
            "height_mm": quote_spec.get("height_mm"),
            "thickness_mm": quote_spec.get("thickness_mm"),
            "copper_weight_oz": quote_spec.get("copper_weight_oz"),
            "qty": build_qty,
            "surface_finish": (quote_row or {}).get("surface_finish"),
            "solder_mask_color": (quote_row or {}).get("solder_mask_color"),
            "assembly": quote_spec.get("assembly"),
            "castellated_pads": n_cast,
            "gold_fingers": n_fingers,
            "material": board_mat,
            "impedance": impedance if impedance["nets"] else None,
            "via_fill": (vias or {}).get("via_fill"),
            "filled_vias": (vias or {}).get("filled_vias"),
            "via_in_pad_unfilled": (vias or {}).get("via_in_pad_unfilled"),
            "via_in_pad_refs": (vias or {}).get("via_in_pad_refs"),
        },
        "release": release,
        "api": {"attempted": bool(use_api), "available": api_ok,
                "note": api_note},
        "human_steps": [
            f"Upload {artifacts.get('gerber_zip', {}).get('path', '<gerber zip>')}"
            f" to {JLCDFM_URL} and review the DFM report (V6: no public API).",
            f"Upload the same zip at {JLC_QUOTE_URL} and confirm the real price"
            " against the estimate above.",
            "If assembling: upload BOM.csv and CPL.csv, then CHECK THE RENDERED"
            " PART PREVIEW for every polarized part (LED/diode/electrolytic) -"
            " rotation corrections are the classic failure mode.",
            "Review, then pay. Payment is always the human's action.",
        ],
    }
    pcba_step = _pcba_step(quote_spec)
    if pcba_step:
        manifest["human_steps"].insert(-1, pcba_step)
    ipc = _zip_netlist(artifacts.get("gerber_zip", {}).get("path"))
    if ipc:
        manifest["human_steps"].insert(-1, (
            f"IPC-D-356 NETLIST: the zip carries {ipc} - keep the 100% "
            "electrical (flying probe) test on and, where the quote page "
            "asks for a netlist, point it at that file, so the fab tests "
            "the board against the design and not against its own gerbers."))
    if n_cast:
        manifest["human_steps"].insert(-1, (
            f"CASTELLATED: the board has {n_cast} castellated pad(s) - set "
            "'Castellated Holes: Yes' on the quote page (the API leg sends "
            "castellatedHoles 1) and confirm the surcharge."))
    if n_fingers:
        manifest["human_steps"].insert(-1, (
            f"GOLD FINGERS: the board has {n_fingers} finger pad(s) that plug "
            "into a slot - set 'Gold Fingers: Yes' and the bevel (30 or 45 "
            "degrees, whichever the slot's drawing asks for) on the quote "
            "page, pick ENIG and not HASL, and read the summary names both "
            "before paying. JLC bevels 0.5 mm of a board up to 1.6 mm thick "
            "and cuts finger copper back to 0.6 mm from the edge (0.65 and "
            "0.75 mm on a 2.0 mm board; jlcpcb.com/blog/pcb-gold-fingers). "
            "The API leg refuses: its gold finger code is not known."))
    if board_mat != fabmaterial.FR4 and not refusal:
        mrow = fabmaterial.row(board_mat)
        manifest["human_steps"].insert(-1, (
            f"HIGH-FREQUENCY MATERIAL: the board is {mrow.get('label')} - "
            "JLC's high-frequency product, not the FR-4 line. On the quote "
            f"page pick that material (JLC's own link sends plateType "
            f"{mrow.get('plate_type')}), thickness "
            f"{manifest['spec_snapshot'].get('thickness_mm') or '?'} mm, "
            f"{'/'.join(mrow.get('surface_finish') or [])}, "
            f"{'/'.join(mrow.get('solder_mask_colors') or [])} mask, and "
            "check the summary names it before paying. No impedance control "
            "is sold on it: leave that option off. See fab/ORDER-NOTES.md."))
    if vias and vias["filled_vias"]:
        import order_quote  # noqa: PLC0415 - same reason
        stopped = order_quote.via_fill_stopped(
            order_quote.load_pricing(order_quote.PRICING),
            manifest["spec_snapshot"].get("layers"), board_mat)
        manifest["human_steps"].insert(-1, (
            f"VIA-FILL: the board has {vias['filled_vias']} filled/capped "
            f"via(s) - {f'{stopped} If the page sells it again, ' if stopped else ''}"
            "select 'Via Covering: Epoxy Filled & Capped' on the quote "
            "page and confirm the surcharge. The API leg refuses until the "
            "POFV code is known, so order this one on the page. See "
            "fab/VIA-FILL.md."))
    elif vias and vias["via_in_pad_unfilled"]:
        manifest["human_steps"].insert(-1, (
            f"VIA-IN-PAD: {_via_remark(vias)} The API remark carries this line; "
            "paste drains down those barrels, so check_wicking has the detail "
            "and fab/VIA-FILL.md the note."))
    for step in (orderchecks.impedance_step(impedance), inventory_step):
        # an unread stackup on the API leg is already a problem line
        if step and not (use_api and impedance["unread"]
                         and step.startswith(impedance["unread"])):
            manifest["human_steps"].insert(-1, step)
    if inventory_problems:
        manifest["inventory_problems"] = inventory_problems
        for msg in reversed(inventory_problems):
            manifest["human_steps"].insert(0, msg)
    if stackup_problems:
        manifest["stackup_problems"] = stackup_problems
        for msg in reversed(stackup_problems):
            manifest["human_steps"].insert(0, msg)
    if via_problems:
        manifest["via_fill_problems"] = via_problems
        for msg in reversed(via_problems):
            manifest["human_steps"].insert(0, msg)
    if board_problems:
        manifest["board_problems"] = board_problems
        for msg in reversed(board_problems):
            manifest["human_steps"].insert(0, msg)
    if castellation_problems:
        manifest["castellation_problems"] = castellation_problems
        for msg in reversed(castellation_problems):
            manifest["human_steps"].insert(0, msg)
    if finger_problems:
        manifest["gold_finger_problems"] = finger_problems
        for msg in reversed(finger_problems):
            manifest["human_steps"].insert(0, msg)
    if upkeep_probs:
        manifest["upkeep_problems"] = upkeep_probs
        for msg in reversed(upkeep_probs):
            manifest["human_steps"].insert(0, msg)
    if picture_probs:
        manifest["picture_problems"] = picture_probs
        for msg in reversed(picture_probs):
            manifest["human_steps"].insert(0, msg)
    if material_problems:
        manifest["material_problems"] = material_problems
        for msg in reversed(material_problems):
            manifest["human_steps"].insert(0, msg)
    if not release["governed"]:
        manifest["human_steps"].insert(0, (
            "UNGOVERNED package (no state.json beside the fab dir): no "
            "release attestation applies. External one-off boards only - a "
            "pipeline board ordered this way has severed its provenance."))
    return manifest


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pcb", required=True)
    ap.add_argument("--fab-dir", required=True)
    ap.add_argument("--quote", help="order_quote.py JSON")
    ap.add_argument("--qty", type=int, help="quantity row to select")
    ap.add_argument("--country",
                    help="ship-to country code for the freight quote "
                         "(e.g. US); without it calculate returns no "
                         "shipList and the grand-total token cannot carry "
                         "freight")
    ap.add_argument("--ship-method",
                    help="pick a quoted shipList option by its options or "
                         "showOptions name (case-insensitive; default: the "
                         "first quoted option); refuses if not quoted")
    ap.add_argument("--copper-oz", type=float,
                    help="EXPLICIT copper-weight override (e.g. 1); waives "
                         "the note-mismatch guard with a permanent COPPER "
                         "WAIVER human_steps note - current paths sized "
                         "for heavier copper are derated")
    ap.add_argument("--api", action="store_true",
                    help="live QUOTE-ONLY API flow (upload -> audit -> "
                         "calculate -> fab/api_quote.json); never creates "
                         "an order")
    ap.add_argument("--api-create", action="store_true",
                    help="REAL MONEY: place the order via pcb/create (no "
                         "sandbox exists); 2-layer boards only (JLC refuses "
                         "4+ with an unclassifiable code 2 - use the web "
                         "cart); requires --api-quote-file and a matching "
                         "--confirm token; refuses when order.json already "
                         "records ANY order (api or web) or an ambiguous "
                         "prior create attempt")
    ap.add_argument("--api-quote-file",
                    help="fresh api_quote.json from a --api run")
    ap.add_argument("--confirm",
                    help='exact "<board> <qty>pcs <total>" token matching '
                         "the api quote")
    ap.add_argument("--ship-json",
                    help="JSON object with ONLY shippingAddress / "
                         "billingAddress / taxOrVATNumber / "
                         "billingAddressFlag for the create payload")
    ap.add_argument("--inventory",
                    help="the JLC account's parts inventory as a file (CSV "
                         "with LCSC and Stock columns, or JSON): an Extended "
                         "part it can't cover makes the package not "
                         "order-ready and names the quantity to buy")
    ap.add_argument("--order-number", help="record a placed order number")
    ap.add_argument("--lock-timeout", type=float, default=None,
                    help="seconds to wait for the order latch lock "
                         f"(<fab-dir>/order.json.lock; default "
                         f"{safelib.DEFAULT_LOCK_TIMEOUT:g}); a busy lock "
                         "refuses (exit 2) and is journaled")
    ap.add_argument("--out",
                    help="write an ADDITIONAL copy of the payload here; the "
                         "canonical <fab-dir>/order.json is always written "
                         "(and is the only record consulted for the "
                         "created-latch)")
    args = ap.parse_args(argv)

    fab_dir = Path(args.fab_dir)
    if not fab_dir.is_dir():
        print(json.dumps({"script": "order_submit", "status": "error",
                          "error": f"FileNotFoundError: fab directory not "
                                   f"found: {fab_dir}"}, indent=1))
        return 2
    # U12 order latch: ONE OS-exclusive hold across load -> check -> create
    # -> finalize. A second creator serializes behind it and then meets the
    # armed latch; a stuck holder makes this run refuse (journaled), never
    # proceed unlocked.
    canonical = fab_dir / "order.json"
    journal = fab_dir / JOURNAL_NAME
    mode = ("api_create" if args.api_create else "api_quote" if args.api
            else "manifest")
    try:
        with safelib.writer_lock(canonical, timeout=args.lock_timeout,
                                 what="order latch"):
            return _main_locked(args, fab_dir, canonical, journal, mode)
    except safelib.LockBusy as exc:
        safelib.append_journal(journal, {"event": "refused", "stage": "lock",
                                         "mode": mode, "reason": str(exc)})
        print(json.dumps({"script": "order_submit", "status": "error",
                          "error": str(exc)}, indent=1))
        return 2


def _main_locked(args, fab_dir: Path, canonical: Path, journal: Path,
                 mode: str) -> int:
    if mode == "api_create":
        safelib.append_journal(journal, {"event": "begin", "mode": mode,
                                         "argv_confirm": args.confirm})
    try:
        man = run(Path(args.pcb), fab_dir,
                  quote=Path(args.quote) if args.quote else None,
                  qty=args.qty, use_api=args.api or args.api_create,
                  order_number=args.order_number,
                  inventory=Path(args.inventory) if args.inventory else None)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"script": "order_submit", "status": "error",
                          "error": f"{type(exc).__name__}: {exc}"}, indent=1))
        return 2

    # The CANONICAL fab/order.json is always the record of truth: prior
    # state (created-latch, api merge, preserved notes) is read from it and
    # every run writes it back, regardless of --out. --out only adds a copy
    # of the payload elsewhere - it can never sidestep the latch.
    out = Path(args.out) if args.out else canonical
    try:
        prior = _load_prior_manifest(canonical)
    except ApiRefused as exc:
        # fail closed WITHOUT rewriting the corrupt canonical record
        safelib.append_journal(journal, {
            "event": "refused", "stage": "latch_load", "mode": mode,
            "reason": str(exc)})
        print(json.dumps({"script": "order_submit", "status": "error",
                          "error": str(exc)}, indent=1))
        return 2
    _merge_prior_api(man, prior)

    api_verdict = None
    if (args.api or args.api_create) and man["api"]["available"]:
        try:
            # U5 (codex C1): a governed workspace orders through its
            # attestation or not at all - refused BEFORE any network call.
            # A blocked disposition (hold restriction, ambiguous create
            # attempt, corrupt record) refuses even beside a valid
            # attestation - blocked outranks everything.
            rel = man.get("release") or {}
            if rel.get("governed") and (
                    not rel.get("valid")
                    or rel.get("disposition") == "blocked"):
                raise ApiRefused(
                    "release attestation missing/invalid or release "
                    "BLOCKED for this governed workspace (disposition "
                    f"{rel.get('disposition') or 'unknown'}): "
                    + "; ".join((rel.get("problems")
                                 or ["no attestation"])[:6])
                    + " - run attest.py build / clear the block first")
            session = _make_session()
            if args.api_create:
                if not (args.api_quote_file and args.confirm):
                    raise ApiRefused(
                        "--api-create requires --api-quote-file and "
                        '--confirm "<board> <qty>pcs <total>"')
                api_verdict = _api_create(
                    session, man, Path(args.api_quote_file), args.confirm,
                    Path(args.ship_json) if args.ship_json else None,
                    canonical=canonical, journal=journal)
            else:
                api_verdict = _api_quote(
                    session, man, Path(args.fab_dir),
                    prior_steps=(prior or {}).get("human_steps"),
                    country=args.country, ship_method=args.ship_method,
                    copper_oz=args.copper_oz)
        except ApiRefused as exc:
            if not exc.recorded:
                man["api"].update({"verdict": "refused", "note": str(exc)})
            api_verdict = "refused"
            if args.api_create:
                safelib.append_journal(journal, {
                    "event": "refused", "stage": "create", "mode": mode,
                    "recorded": bool(exc.recorded), "reason": str(exc)})
        except jlcapi.JlcApiError as exc:
            man["api"].update({"verdict": "transport", "note": str(exc)})
            api_verdict = "transport"
            if args.api_create:
                safelib.append_journal(journal, {
                    "event": "transport", "stage": "create", "mode": mode,
                    "reason": str(exc)})

        # a recorded created order is never downgraded by later runs: the
        # fresh outcome lands in last_quote_verdict / last_create_verdict,
        # and a failed re-quote flags surviving quote pointers as stale.
        # Sticky on recorded ids OR a prior "created" verdict - an ids-less
        # created record (S-2) must stay pinned too.
        rec = man["api"].get("order") or {}
        prior_created = (prior or {}).get("api", {}).get("verdict") == "created"
        if (rec.get("batchNum") or rec.get("orderId") or prior_created) \
                and api_verdict not in (None, "created"):
            key = ("last_create_verdict" if args.api_create
                   else "last_quote_verdict")
            man["api"][key] = api_verdict
            man["api"]["verdict"] = "created"
        if not args.api_create and api_verdict not in (None, "ok") \
                and ("quote_real" in man["api"]
                     or "api_quote_json" in man["api"]):
            man["api"]["quote_stale"] = True

    text = safelib.atomic_write_json(canonical, man)
    if out.resolve() != canonical.resolve():
        safelib.atomic_write_text(out, text)
        man["order_json_copy"] = str(out)
    man["order_json"] = str(canonical)
    man["attempt_journal"] = str(journal) if journal.exists() else None
    print(json.dumps(man, indent=1))

    if args.api or args.api_create:
        if not man["api"]["available"]:
            code = 2
        elif api_verdict not in ("ok", "scope_pending", "created", "skipped"):
            code = 2
        else:
            code = 1 if man["status"] in ("incomplete",
                                          "not_order_ready") else 0
    else:
        code = 1 if man["status"] in ("incomplete", "not_order_ready") else 0
    if args.api_create:
        safelib.append_journal(journal, {
            "event": "end", "mode": mode, "verdict": api_verdict,
            "status": man["status"], "exit": code})
    return code


if __name__ == "__main__":
    raise SystemExit(main())
