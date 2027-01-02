"""check_fp_package: each part's footprint against the package of the part
it names (lib/pkgname.py reads both names), and a passive's Value against
its LCSC record (docs/miss-taxonomy.md class 1; flexgrid-v3-1/-2,
ice1usb-r01-1). No network: JLC's answers are injected."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import case_limits  # noqa: E402
import check_fp_package as cfp  # noqa: E402
import pkgname  # noqa: E402
import verify_all  # noqa: E402

SMD = '\t\t(pad "{n}" smd rect (at {x} 0) (size 1 1) (layers "F.Cu"))\n'
THT = ('\t\t(pad "{n}" thru_hole circle (at {x} 0) (size 1.6 1.6) '
       '(drill 0.8) (layers "*.Cu"))\n')


def footprint(ref, fpid, value, props=None, pads=2, kind=SMD, attr="smd"):
    p = "".join(f'\t\t(property "{k}" "{v}" (at 0 0 0) (layer "F.Fab"))\n'
                for k, v in {"Reference": ref, "Value": value,
                             **(props or {})}.items())
    pd = "".join(kind.format(n=i + 1, x=i) for i in range(pads))
    return (f'\t(footprint "{fpid}"\n\t\t(layer "F.Cu")\n\t\t(at 10 10)\n'
            f'{p}\t\t(attr {attr})\n{pd}\t)\n')


def board(tmp_path, *fps, parts=None):
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text('(kicad_pcb\n\t(version 20240108)\n' + "".join(fps) + ")\n",
                   encoding="utf-8")
    if parts is not None:
        (tmp_path / "parts.json").write_text(json.dumps({"parts": parts}),
                                             encoding="utf-8")
    return pcb


def jlc(rows):
    """A fetch that answers JLC's search with `rows` filtered by keyword."""
    asked = []

    def fetch(method, url, body=None):
        asked.append(body["keyword"])
        kw = body["keyword"].upper()
        hit = [r for r in rows if kw in (r["componentCode"].upper(),)
               or kw in r["componentModelEn"].upper()]
        return {"code": 200, "data": {"componentPageInfo": {"list": hit}}}
    fetch.asked = asked
    return fetch


def row(code, model, package, describe=""):
    return {"componentCode": code, "componentModelEn": model,
            "componentSpecificationEn": package, "describe": describe}


def run(pcb, live=False, fetch=None, table=None, cache=None):
    codes, refs = cfp.parts_json_records(cfp.find_parts_json(pcb))
    recs = cfp.Records(codes, table or {}, live, cache, fetch, refs=refs,
                       part_recs=cfp.part_records(pcb.parent))
    return cfp.check(pcb, recs)


# ---------------------------------------------------------------- pkgname

@pytest.mark.parametrize("part,fp,hit", [
    ("SOIC-8", "Package_SO:SOIC-8_5.23x5.23mm_P1.27mm", "150 mil"),
    ("SOIC-8", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", None),
    ("DO-41", "Diode_SMD:D_SOD-123F", "through hole"),
    ("SOD-123", "Diode_SMD:D_SOD-123F", None),          # one land pattern
    ("SOD-323", "Diode_SMD:D_SOD-123", "SOD-323"),
    ("0402", "Capacitor_SMD:C_0603_1608Metric", "0402"),
    ("SOT-23-5", "Package_TO_SOT_SMD:SOT-23", "5 pins"),
    ("SOT-23-5", "Package_TO_SOT_SMD:SOT-23-5", None),
    # a listing's bare SOT-23 / SC-70 states no count (#1575): no pin call
    # against more pins, but a stated count still is one
    ("SOT-23", "aiee:SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BR", None),
    ("SC-70", "Package_TO_SOT_SMD:SOT-363_SC-70-6", None),
    ("SOT-23-3", "Package_TO_SOT_SMD:SOT-23-6", "3 pins"),
    ("SOT-323", "Package_TO_SOT_SMD:SOT-363_SC-70-6", "3 pins"),
    ("QFN-32(5x5)", "Package_DFN_QFN:QFN-32-1EP_5x5mm_P0.5mm_EP3.45x3.45mm",
     None),
    ("QFN-32(4x4)", "Package_DFN_QFN:QFN-32-1EP_5x5mm_P0.5mm_EP3.45x3.45mm",
     "4x4"),
    ("TSSOP-20", "Package_SO:SOIC-20W_7.5x12.8mm_P1.27mm", "pitch"),
    ("SO-8FL", "aiee:DFN-5_L4.9-W5.9-P1.27-LS6.2-BL", None),  # 5x6 power SON
    ("SMA(DO-214AC)", "Diode_SMD:D_SMA", None),
])
def test_pkgname_compare(part, fp, hit):
    why = pkgname.compare(pkgname.describe(part), pkgname.describe(fp), None)
    if hit is None:
        assert why == []
    else:
        assert why and hit in " ".join(why), why


# gaps 300: names pkgname reads since the read-rate survey of the training
# listings and KiCad's own library. A planted mismatch in each new family
# and a quiet twin that fits, then near-twin families that never pass for
# one another on body, pins and pitch alone.
@pytest.mark.parametrize("part,fp,hit", [
    ("PLCC-28(11.5x11.5)", "Package_LCC:PLCC-32_11.4x14.0mm_P1.27mm",
     "28 pins"),
    ("PLCC-32(11.4x14)", "Package_LCC:PLCC-32_11.4x14.0mm_P1.27mm", None),
    ("HVQFN-32-EP(5x5)", "Package_DFN_QFN:QFN-32-1EP_7x7mm_P0.65mm",
     "5x5"),
    ("HVQFN-32-EP(5x5)",
     "Package_DFN_QFN:QFN-32-1EP_5x5mm_P0.5mm_EP3.45x3.45mm", None),
    ("UFQFPN-48(7x7)", "Package_QFP:LQFP-48_7x7mm_P0.5mm", "NOLEAD"),
    ("UFQFPN-48(7x7)", "Package_DFN_QFN:QFN-48-1EP_7x7mm_P0.5mm", None),
    ("VFBGA-48(6x8)", "Package_BGA:BGA-64_9.0x9.0mm_Layout10x10_P0.8mm",
     "48 pins"),
    ("CDIP-16", "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", "through hole"),
    ("CERDIP-14", "Package_DIP:DIP-14_W7.62mm", None),
    ("TSOPII-54", "Package_SO:TSOP-I-54", "TSOP-II"),
    ("TSOP-II-54", "Package_SO:TSOP-II-54_22.2x10.16mm_P0.8mm", None),
    # Nexperia's TSSOP6 is SOT363 (74LVC2G14GW, LCSC C6085 `TSSOP-6`)
    ("TSSOP-6", "aiee:SC-70-6_L2.2-W1.3-P0.65-LS2.1-BL", None),
    ("TSSOP-6", "Package_TO_SOT_SMD:SOT-363_SC-70-6", None),
    ("TSSOP-5", "Package_TO_SOT_SMD:SOT-353_SC-70-5", None),
    ("TSSOP-6", "Package_TO_SOT_SMD:SOT-23-6", "SC-70"),
    ("TSSOP-8", "Package_SO:TSSOP-8_4.4x3mm_P0.65mm", None),
    ("SOPowerPAD-8", "Package_SO:TSSOP-8_4.4x3mm_P0.65mm", "pitch"),
    ("SOPowerPAD-8", "Package_SO:SOIC-8-1EP_3.9x4.9mm_P1.27mm_EP2.29x3mm",
     None),
    ("LGA-14(2.5x3)", "Package_LGA:Bosch_LGA-14_3x2.5mm_P0.5mm", None),
    ("LGA-14(2.5x3)", "Package_LGA:LGA-14_2x2mm_P0.35mm", "2x2"),
    # near twins: only the family differs, and that alone refuses
    ("PLCC-20(9x9)", "x:LCC-20_9x9mm_P1.27mm", "PLCC"),
    ("HLGA-10(2.5x2.5)", "x:LGA-10_2.5x2.5mm_P0.5mm", "HLGA"),
    ("DSBGA-10", "x:TFBGA-10_1.36x1.86mm_P0.5mm", "WLCSP"),
    ("WLCSP-100", "x:VFBGA-100_4.4x4.4mm_P0.4mm", "WLCSP"),
    # EasyEDA names a wafer-level land a bare BGA (LMG1020YFFR on the
    # PTMAG3001A2YBGR's six bumps): the same land when count, body and
    # pitch are all stated and agree; one that differs or is missing refuses
    ("DSBGA-6 (0.8x1.2mm WCSP)", "aiee:BGA-6_L1.3-W0.8-P0.40-TL", None),
    ("WLCSP-6_0.8x1.2mm_P0.4mm", "aiee:BGA-6_L1.3-W0.8-P0.40-TL", None),
    ("DSBGA-6", "aiee:BGA-6_L1.3-W0.8-P0.40-TL", "WLCSP"),
    ("DSBGA-5(0.8x1.2)", "aiee:BGA-6_L1.3-W0.8-P0.40-TL", "WLCSP"),
    ("DSBGA-6(0.8x1.2)", "aiee:BGA-6_L1.5-W1.0-P0.50-TL", "WLCSP"),
    ("DSBGA-6(0.8x1.2)", "aiee:BGA-6_L1.3-W0.8-TL", "WLCSP"),
    ("DSBGA-6(0.8x1.2)", "x:BGA-6_0.8x1.2mm_P0.65mm", "WLCSP"),
    ("WLCSP-6_0.8x1.2mm_P0.35mm", "x:BGA-6_0.8x1.2mm_P0.4mm", "WLCSP"),
    ("DSBGA-6(0.8x1.2)", "x:TFBGA-6_0.8x1.2mm_P0.4mm", "WLCSP"),
    ("TFBGA-100(8x8)", "Package_BGA:TFBGA-100_8x8mm_Layout10x10_P0.8mm",
     None),
    # gaps 316: the gull-wing SMDIP is its own surface-mount land, never
    # the through-hole DIP's nor an SOIC's, and reads its pin count
    ("SMDIP-8", "Package_DIP:DIP-8_W7.62mm", "surface mount"),
    ("DIP-8", "Package_DIP:SMDIP-8_W7.62mm", "through hole"),
    ("SMDIP-8", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "SMDIP"),
    ("SMDIP-8", "Package_DIP:SMDIP-10_W7.62mm", "8 pins"),
    ("SMDIP-10", "Package_DIP:SMDIP-10_W7.62mm", None),
    # gaps 317: height and maker letters in front of a no-lead, LGA or
    # ball-grid stem, read only with a pin count and a bracketed body
    ("DHVQFN-14(2.5x3)", "Package_DFN_QFN:DHVQFN-14-1EP_2.5x3mm_P0.5mm",
     None),
    ("DHVQFN-14(2.5x3)", "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm",
     "14 pins"),
    ("UTDFN-6(1.6x1.6)", "x:UDFN-6_1.6x1.6mm_P0.5mm", None),
    ("UTDFN-6(1.6x1.6)", "x:UDFN-6_2x2mm_P0.65mm", "1.6x1.6"),
    ("X2SON-8(1.5x1.5)", "x:X2SON-8_1.5x1.5mm_P0.4mm", None),
    ("X2SON-8(1.5x1.5)", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "NOLEAD"),
    ("SQFN-16-EP(3x3)", "Package_DFN_QFN:QFN-16-1EP_4x4mm_P0.65mm", "3x3"),
    ("SQFN-16-EP(3x3)", "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm", None),
    ("LBGA-256(17x17)", "Package_BGA:LFBGA-256_17x17mm_Layout16x16_P1.0mm",
     None),
    ("LBGA-256(17x17)", "Package_BGA:BGA-324_17x17mm_Layout18x18_P1.0mm",
     "256 pins"),
    ("MAPBGA-121(8x8)", "x:BGA-144_8x8mm_P0.65mm", "121 pins"),
    ("MAPBGA-121(8x8)", "x:BGA-121_8x8mm_P0.65mm", None),
    ("LLGA-14(2.5x3)", "Package_LGA:Bosch_LGA-14_3x2.5mm_P0.5mm", None),
    ("LLGA-14(2.5x3)", "Package_LGA:LGA-14_2x2mm_P0.35mm", "2x2"),
    # IPC-7351 land names: the SOT body from pitch and span, the SOIC's
    # width from its span, the no-lead body from the 3-number form
    ("SOT95P280X145-5N", "Package_TO_SOT_SMD:SOT-23-6", "5 pins"),
    ("SOT95P280X145-5N", "Package_TO_SOT_SMD:SOT-23-5", None),
    ("SOT65P210X110-6N", "Package_TO_SOT_SMD:SOT-23-6", "SC-70"),
    ("SOT65P210X110-6N", "Package_TO_SOT_SMD:SOT-363_SC-70-6", None),
    ("SOT50P160X60-6N", "Package_TO_SOT_SMD:SOT-23-6", "SOT-563"),
    ("SOT50P160X60-6N", "Package_TO_SOT_SMD:SOT-563", None),
    ("SOIC127P1030X265-16N", "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", "300 mil"),
    ("SOIC127P1030X265-16N", "Package_SO:SOIC-16W_7.5x10.3mm_P1.27mm", None),
    ("SOP65P640X120-14N", "Package_SO:SOIC-14_3.9x8.7mm_P1.27mm", "pitch"),
    ("QFN50P300X300X100-17N", "Package_DFN_QFN:QFN-16-1EP_4x4mm_P0.65mm",
     "3x3"),
    ("QFN50P300X300X100-17N", "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm", None),
    # ST's CCLGA, TI's SOT-583 and VQFN-HR, and the metal can: cans on one
    # lead circle are told apart on pin count only
    ("CCLGA-10L(3.5x3.5)", "x:CCLGA-10L_2.5x2.5mm", "3.5x3.5"),
    ("CCLGA-10L(2.5x2.5)", "x:CCLGA-10L_2.5x2.5mm", None),
    ("CCLGA-10L(2.5x2.5)", "x:LGA-10_2.5x2.5mm_P0.5mm", None),
    # JLC names ST's holed-cap LGA a QFN: pins and body still compared
    ("QFN-16(3x3)", "lab:HCLGA-16L", None),
    ("QFN-16(3x3)", "x:HCLGA-16L_3x3mm", None),
    ("QFN-14(3x3)", "lab:HCLGA-16L", "14 pins"),
    ("QFN-16(4x4)", "x:HCLGA-16L_3x3mm", "4x4"),
    ("QFN-16(3x3)", "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm", "NOLEAD"),
    ("SOT-583", "Package_TO_SOT_SMD:SOT-563", "SOT-583"),
    ("SOT-583", "x:SOT-583-8", None),
    ("VQFN-HR10(3x3)", "x:VQFN-HR-12_3x3mm", "10 pins"),
    ("VQFN-HR12(3x3)", "x:VQFN-HR-12_3x3mm", None),
    ("TO-99-8", "x:TO-100-10", "8 pins"),
    ("TO-99-8", "Package_TO_SOT_THT:TO-5-8", None),
    ("TO-99-8", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "through hole"),
    # gaps 318: height and maker letters in front of a small-outline name,
    # read with a pin count and a body (JEITA ED-7303); planted: the 3 mm
    # HVSSOP body on SOIC-8 pads, the pitch a KiCad name states
    ("HVSSOP-8(3x3)", "Package_SO:MSOP-8_3x3mm_P0.65mm", None),
    ("HVSSOP-8(3x3)", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "150 mil"),
    ("LSSOP-16(4.4x5.0)", "Package_SO:TSSOP-16_4.4x5mm_P0.65mm", None),
    ("LSSOP-16(4.4x5.0)", "Package_SO:SSOP-16_5.3x6.2mm_P0.65mm", "208 mil"),
    ("WSOP-6(3x3)", "Package_SO:TSOP-6_1.65x3.05mm_P0.95mm", "SOT-23"),
    ("TSSOP-48_6.1x12.5mm_P0.5mm", "Package_SO:TVSOP-48_4.4x9.7mm_P0.4mm",
     "pitch"),
    ("HVSSOP-10(3x3)", "Package_SO:HVSSOP-10-1EP_3x3mm_P0.5mm_EP1.57x1.88mm",
     None),
])
def test_pkgname_widened_families(part, fp, hit):
    why = pkgname.compare(pkgname.describe(part), pkgname.describe(fp), None)
    if hit is None:
        assert why == []
    else:
        assert why and hit in " ".join(why), why


def test_every_capture_group_is_a_listed_pin_count():
    """gaps 316: describe reads a family's first capture group as its pin
    count only for the families listed so; SOT-23 and SC-70 read theirs
    through _count. A new family with a group must be placed in one."""
    for fam, rx, _mount, _pins in pkgname._FAMILIES:
        if re.compile(rx).groups:
            assert fam in pkgname._PIN_GROUP or fam in ("SOT-23", "SC-70"), fam
    assert pkgname.describe("SMDIP-10_W11.48mm")["pins"] == 10


def test_unlisted_family_group_is_not_read_as_pins(monkeypatch):
    """A family whose group is a size, not a count, keeps its default."""
    monkeypatch.setattr(pkgname, "_FAMILIES",
                        [("FAKE", r"FAKE-?(\d+)MIL", "smd", 4)])
    assert pkgname.describe("FAKE-150MIL")["pins"] == 4


@pytest.mark.parametrize("name", [
    "-", "SMD", "TH-23P", "Module", "LCC", "SMD,18x14.3mm", "TFSOP-48",
    "ESP32-S3-WROOM-1U", "PLCC-20_SMD-Socket", "Infineon_PG-DSO-12-11",
    # gaps 317: a word that only ends in a family stem, a letter run that
    # is no height or maker prefix, a prefixed stem with no bracketed body,
    # and IPC names whose numbers are spans or a ball map, not a body
    "ABCBGA-64(5x5)", "DEBUGA-64(5x5)", "COMBGA-8(3x3)", "ZZQFN-16(3x3)",
    "LBGA-256", "QFP50P1200X1200X160-64N", "BGA64C80P8X8_600X600X140",
    "SOT80P300X100-3N", "SMD,25.5x18mm",
    # gaps 318: the same on small-outline names: an unknown letter run, a
    # word that only ends in SOP, a prefixed stem with no body
    "ABCSOP-8(3x3)", "ISOP-8(3x3)", "XYZSOIC-8(3.9x4.9)", "LTVWSOP-8(3x3)",
    "HVSSOP-8", "PSOP-44", "LSOP-8"])
def test_names_that_say_no_family_stay_unread(name):
    """A body size, a bare mount or a code with no drawing cited names no
    family: unread, never a guess (a socket for a PLCC is no PLCC land)."""
    assert pkgname.describe(name)["family"] is None


def test_sma_coax_connector_is_not_the_diode_case():
    assert pkgname.describe("SMA_BAT_Wireless_BWSMA-KWE-Z001")["family"] \
        is None


# ---------------------------------------------------------------- check

def test_lcsc_code_package_against_footprint(tmp_path):
    # ice1usb-r01-1's shape: a 150 mil SOIC-8 flash on the 208 mil pads
    pcb = board(tmp_path, footprint(
        "U5", "Package_SO:SOIC-8_5.23x5.23mm_P1.27mm", "W25Q80",
        {"LCSC": "C12345"}, pads=8),
        parts=[{"lcsc": "C12345", "mpn": "W25Q80DVSNIG", "package": "SOIC-8"}])
    viols, facts = run(pcb)
    assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]
    assert viols[0]["severity"] == "error" and viols[0]["refs"] == ["U5"]
    assert facts["judged"] == 1


def test_bare_sot23_listing_is_no_pin_count(tmp_path):
    # #1575, car-logger U2: LMR51610XDBVR (C20539658) is listed bare
    # "SOT-23"; TI's DBV is the 6-lead body its footprint draws. Before,
    # "the part has 3 pins, the footprint 6" was a false error.
    parts = [{"lcsc": "C20539658", "mpn": "LMR51610XDBVR",
              "package": "SOT-23"}]
    pcb = board(tmp_path, footprint(
        "U2", "aiee:SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BR", "LMR51610XDBVR",
        {"LCSC": "C20539658"}, pads=6), parts=parts)
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 1
    # a listing that states its count is still held to it
    parts[0]["package"] = "SOT-23-3"
    pcb = board(tmp_path, footprint(
        "U2", "aiee:SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BR", "LMR51610XDBVR",
        {"LCSC": "C20539658"}, pads=6), parts=parts)
    viols, _ = run(pcb)
    assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]


def test_jlcpn_field_and_value_mismatch(tmp_path):
    # flexgrid-v3-2: "100 uF" with JLCPN C12530, a 2.2 uF 0402, on 0603
    fetch = jlc([row("C12530", "CL05A225MQ5NSNC", "0402",
                     "6.3V 2.2uF X5R ±20% 0402 MLCC")])
    pcb = board(tmp_path, footprint(
        "C9", "Capacitor_SMD:C_0603_1608Metric", "100 uF", {"JLCPN": "C12530"}))
    viols, facts = run(pcb, live=True, fetch=fetch)
    assert sorted(v["kind"] for v in viols) == [
        "footprint_package_mismatch", "lcsc_value_mismatch"]
    assert facts["values_judged"] == 1


def test_value_named_diode_judged_only_when_jlc_agrees(tmp_path):
    # flexgrid-v3-1: 1N5819 (a DO-41 part by that exact name) on SOD-123F
    fp = footprint("D1", "Diode_SMD:D_SOD-123F", "1N5819")
    pcb = board(tmp_path, fp)
    agree = jlc([row("C2480", "1N5819", "DO-41"), row("C8598", "1N5819",
                 "DO-41"), row("C64885", "B5819W", "SOD-123")])
    viols, _ = run(pcb, live=True, fetch=agree)
    assert [(v["kind"], v["severity"]) for v in viols] == [
        ("footprint_package_mismatch", "warning")]
    # sold in DO-41 and SOD-123: the footprint fits exactly one, so it is
    # judged and passes
    split = jlc([row("C2480", "1N5819", "DO-41"),
                 row("C9999", "1N5819", "SOD-123")])
    viols, facts = run(pcb, live=True, fetch=split)
    assert viols == [] and facts["judged"] == 1


def test_quiet_cases(tmp_path):
    pcb = board(
        tmp_path,
        footprint("R1", "Resistor_SMD:R_0402_1005Metric", "10k",
                  {"LCSC": "C25744"}),
        footprint("U1", "Package_TO_SOT_SMD:SOT-23-5", "AP2112K",
                  {"LCSC": "C51118"}, pads=5),
        footprint("J1", "aiee:USC-C-SMD_USB4085-GF-A", "USB",
                  {"LCSC": "C7095263"}, pads=6, kind=THT, attr="through_hole"),
        footprint("H1", "MountingHole:MountingHole_3.2mm", "MH"),
        parts=[{"lcsc": "C25744", "package": "R0402",
                "description": "10kΩ 62.5mW 0402 Chip Resistor"},
               {"lcsc": "C51118", "package": "SOT-23-5"},
               {"lcsc": "C7095263", "package": "USC-C-SMD_USB4085-GF-A"}])
    viols, facts = run(pcb)
    assert viols == []
    # J1's package name says only "SMD" against THT pads: not judged
    assert facts["judged"] == 2 and facts["values_judged"] == 1
    assert facts["not_judged"] == {"the package names give only a mount": 1,
                                   "no part number on the footprint": 1}


def test_value_with_a_space_before_the_unit(tmp_path):
    pcb = board(tmp_path, footprint(
        "C5", "Capacitor_SMD:C_0402_1005Metric", "100 nF", {"LCSC": "C1525"}),
        footprint("C6", "Capacitor_SMD:C_0402_1005Metric", "100 pF",
                  {"LCSC": "C1525"}),
        parts=[{"lcsc": "C1525", "package": "0402",
                "description": "100nF 16V X7R ±10% 0402 MLCC"}])
    viols, facts = run(pcb)
    assert [v["refs"] for v in viols] == [["C6"]]
    assert facts["values_judged"] == 2


def test_parts_json_refdes_wins_over_a_stale_board_field(tmp_path):
    pcb = board(tmp_path, footprint(
        "R42", "Resistor_SMD:R_0402_1005Metric", "100k", {"LCSC": "C25744"}),
        parts=[{"lcsc": "C25744", "package": "R0402", "refdes": ["R1"],
                "description": "10kΩ 0402"},
               {"lcsc": "C25741", "package": "R0402", "refdes": ["R42"],
                "description": "100kΩ 0402"}])
    viols, facts = run(pcb)
    assert viols == [] and facts["values_judged"] == 1


def test_offline_names_what_it_could_not_judge(tmp_path):
    pcb = board(tmp_path, footprint("D1", "Diode_SMD:D_SOD-123F", "1N5819"),
                footprint("C1", "Capacitor_SMD:C_0603_1608Metric", "1u",
                          {"LCSC": "C99999999"}))
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 0
    assert set(facts["not_judged"]) == {
        "a generic name sold in other packages too (--live asks JLC which)",
        "no record of the code (--live asks JLC)"}


def test_live_answers_are_cached(tmp_path):
    fetch = jlc([row("C2480", "1N5819", "DO-41")])
    pcb = board(tmp_path, footprint("D1", "Diode_SMD:D_SOD-123F", "1N5819"))
    run(pcb, live=True, fetch=fetch, cache=tmp_path / "c")
    run(pcb, live=True, fetch=fetch, cache=tmp_path / "c")
    assert fetch.asked == ["1N5819"]


def test_cli_exit_codes(tmp_path):
    pcb = board(tmp_path, footprint("C9", "Capacitor_SMD:C_0603_1608Metric",
                                    "2.2u", {"LCSC": "C12530"}),
                parts=[{"lcsc": "C12530", "package": "0402"}])
    assert cfp.main(["--pcb", str(pcb), "--cache", "",
                     "--out", str(tmp_path / "r.json")]) == 1
    assert cfp.main(["--pcb", str(tmp_path / "none.kicad_pcb")]) == 2


def test_registered():
    assert "check_fp_package" in [c["name"] for c in verify_all.load_checks()]


def test_greek_mu_and_melf_0204(tmp_path):
    # echoplayer writes "10 μF" with the Greek mu; glasgow's MELF-0204
    # parts sit on MiniMELF footprints, the same 0204 body
    pcb = board(
        tmp_path,
        footprint("C1", "Capacitor_SMD:C_0805_2012Metric", "10 μF",
                  {"LCSC": "C15850"}),
        footprint("R34", "Resistor_SMD:R_MiniMELF_MMA-0204", "1k",
                  {"LCSC": "C123"}),
        parts=[{"lcsc": "C15850", "package": "0805",
                "description": "10uF 25V X5R 0805 MLCC"},
               {"lcsc": "C123", "package": "MELF-0204",
                "description": "1kΩ MELF resistor"}])
    viols, facts = run(pcb)
    assert viols == []
    assert facts["judged"] == 2 and facts["values_judged"] == 2


def test_value_name_in_another_mount_not_judged(tmp_path):
    # sizif: BAT85 is a DO-35 part; JLC stocks only the LL-34 one
    pcb = board(tmp_path, footprint(
        "D4", "Diode_THT:D_DO-35_SOD27_P7.62mm_Horizontal", "BAT85",
        kind=THT, attr="through_hole"))
    fetch = jlc([row("C82531", "BAT85", "LL-34")])
    viols, facts = run(pcb, live=True, fetch=fetch)
    assert viols == [] and facts["judged"] == 0


# ------------------------------------------------- MPN ordering codes (#1202)

import mpn_decode  # noqa: E402

SOIC16 = "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm"


@pytest.mark.parametrize("mpn,fpid,pads,hit", [
    # TI package designator: PW is TSSOP 0.65 mm, D the 3.9 mm SOIC
    ("SN74HC595PWR", SOIC16, 16, "pitch"),
    ("SN74HC595DR", SOIC16, 16, None),
    # Microchip -SU is the 8S2 208 mil SOIC, not the 150 mil one
    ("ATTINY85-20SU", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", 8, "208 mil"),
    ("ATTINY85-20SU", "Package_SO:SOIC-8_5.23x5.23mm_P1.27mm", 8, None),
    ("ATTINY85-20PU", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", 8, "through"),
    ("ATTINY85-20PU", "Package_DIP:DIP-8_W7.62mm", 8, None),
    # ST pin-count letter: C is 48 pins (LQFP 7x7), R 64
    ("STM32F103C8T6", "Package_QFP:LQFP-64_10x10mm_P0.5mm", 64, "48 pins"),
    ("STM32F103C8T6", "Package_QFP:LQFP-48_7x7mm_P0.5mm", 48, None),
    ("STM32F103C8U6", "Package_QFP:LQFP-48_7x7mm_P0.5mm", 48, "QFP"),
    # Nexperia: PW TSSOP, D SO
    ("74HC595PW,118", SOIC16, 16, "pitch"),
    ("74HC595D,653", SOIC16, 16, None),
    # PowerPAK 1212-8 is 3.3x3.3, not the 5x6 PowerPAK SO-8
    ("SIS412DN-T1-GE3", "Package_SO:Vishay_PowerPAK_SO-8_Single", 8,
     "POWER-SO8"),
    ("SIS412DN-T1-GE3", "Package_DFN_QFN:Vishay_PowerPAK_1212-8_Single", 8,
     None),
    # Microchip MCP1700 MB is SOT-89, TT SOT-23
    ("MCP1700T-3302E/MB", "Package_TO_SOT_SMD:SOT-23", 3, "SOT-89"),
    ("MCP1700T-3302E/TT", "Package_TO_SOT_SMD:SOT-23", 3, None),
])
def test_mpn_ordering_code_offline(tmp_path, mpn, fpid, pads, hit):
    tht = "DIP" in fpid
    pcb = board(tmp_path, footprint("U1", fpid, "x", {"MPN": mpn},
                                    pads=pads, kind=THT if tht else SMD,
                                    attr="through_hole" if tht else "smd"))
    viols, facts = run(pcb)
    assert facts["judged"] == 1, facts
    if hit is None:
        assert viols == []
    else:
        assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]
        assert viols[0]["severity"] == "error"
        assert hit in viols[0]["msg"], viols[0]["msg"]
        assert "mpn_packages.yaml" in viols[0]["msg"]


def test_mpn_that_does_not_decode_is_not_judged(tmp_path):
    # no entry, or an entry's prefix with a code letter it has no row for
    pcb = board(tmp_path,
                footprint("U1", SOIC16, "x", {"MPN": "XYZ1234ABC"}, pads=16),
                footprint("U2", SOIC16, "x", {"MPN": "SN74HC595QQ"}, pads=16),
                # a little-logic part with a standard-logic letter (TI's DBV
                # cut short): not Nexperia's DB, so not decoded
                footprint("U3", "Package_TO_SOT_SMD:SOT-23-5", "x",
                          {"MPN": "74AHCT1G125DB"}, pads=5))
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 0
    assert facts["not_judged"] == {"an MPN is looked up only with --live": 3}


def test_another_makers_mpn_is_not_decoded(tmp_path):
    fp = footprint("U1", SOIC16, "x", {"MPN": "74HC595PW,118",
                                       "Manufacturer": "Toshiba"}, pads=16)
    viols, facts = run(board(tmp_path, fp))
    assert viols == [] and facts["judged"] == 0
    fp = footprint("U1", SOIC16, "x", {"MPN": "74HC595PW,118",
                                       "Manufacturer": "Nexperia"}, pads=16)
    viols, _ = run(board(tmp_path, fp))
    assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]


def test_value_named_part_decoded_is_a_warning(tmp_path):
    pcb = board(tmp_path, footprint(
        "U1", "Package_QFP:LQFP-64_10x10mm_P0.5mm", "STM32F103C8T6", pads=64))
    viols, _ = run(pcb)
    assert [(v["kind"], v["severity"]) for v in viols] == [
        ("footprint_package_mismatch", "warning")]
    pcb = board(tmp_path, footprint(
        "U1", "Package_QFP:LQFP-48_7x7mm_P0.5mm", "STM32F103C8T6", pads=48))
    assert run(pcb)[0] == []


def test_code_without_a_readable_package_falls_back_to_the_mpn(tmp_path):
    # the LCSC code has no record offline; the MPN field still decodes
    fp = footprint("U1", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "x",
                   {"LCSC": "C89852", "MPN": "ATTINY85-20SU"}, pads=8)
    viols, facts = run(board(tmp_path, fp))
    assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]
    assert "MPN field" in facts["parts"][0]["from"]
    # the record's own model decodes when its package name is not read
    pcb = board(tmp_path, footprint(
        "U1", "Package_SO:SOIC-8_5.23x5.23mm_P1.27mm", "x",
        {"LCSC": "C89852"}, pads=8),
        parts=[{"lcsc": "C89852", "mpn": "ATTINY85-20SU", "package": "?"}])
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 1


def test_mpn_table_rows_are_cited_and_regexes_compile():
    entries = mpn_decode.load()
    assert entries
    for e in entries:
        assert e["verified"] is True, e["name"]
        rows = [e.get("row")] + [r for g in (e.get("groups") or {}).values()
                                 for r in g.values()] + (
            e.get("combos") or []) + list((e.get("sizes") or {}).values())
        for r in filter(None, rows):
            for c in r.get("cite") or []:
                assert c["doc"] and c["page"] and c["quote"] and c["sha256"]
            assert r.get("size") is None or r["size"] in e["sizes"], r
            fam = r.get("family")
            assert fam is None or fam in {
                f for f, *_ in pkgname._FAMILIES} | {"NOLEAD"}, fam


@pytest.mark.parametrize("part,fp,hit", [
    ("SOT-563", "Package_TO_SOT_SMD:SOT-23-6", "SOT-563"),
    ("SOT-563", "Package_TO_SOT_SMD:SOT-563", None),
    ("PowerPAK 1212-8", "Package_SO:Vishay_PowerPAK_SO-8_Single", "NOLEAD"),
    ("PowerPAK 1212-8", "Package_DFN_QFN:Vishay_PowerPAK_1212-8_Single",
     None),
])
def test_pkgname_sot563_and_powerpak1212(part, fp, hit):
    why = pkgname.compare(pkgname.describe(part), pkgname.describe(fp), None)
    assert (why == []) if hit is None else (hit in " ".join(why)), why


# ------------------------------------------------- value against the case

CAP = "Capacitor_SMD:C_{}_{}Metric"
RES = "Resistor_SMD:R_{}_{}Metric"


@pytest.mark.parametrize("ref,fpid,value,props,hit", [
    # a capacitor over its case's largest part, and its quiet twin
    ("C1", CAP.format("0402", "1005"), "100uF", {}, True),
    ("C1", CAP.format("0402", "1005"), "22uF", {}, False),
    ("C1", CAP.format("0402", "1005"), "100nF", {}, False),
    ("C1", CAP.format("1210", "3225"), "100uF", {}, False),
    # a Value that packs value, case and voltage with underscores
    ("C4", "Capacitor_SMD:C_0402", "C_100u_0402_6.3V_20%_X5R", {}, True),
    ("C4", "Capacitor_SMD:C_0402", "C_0.1u_0402_10V_10%_JB", {}, False),
    # the voltage column: 10 uF is sold in 0402 at 10 V, not at 25 V
    ("C2", CAP.format("0402", "1005"), "10uF 25V", {}, True),
    ("C2", CAP.format("0402", "1005"), "10uF 10V", {}, False),
    # the dielectric: X7R 0402 tops out well below X5R
    ("C3", CAP.format("0402", "1005"), "10uF",
     {"Dielectric": "X7R", "Voltage": "16V"}, True),
    ("C3", CAP.format("0402", "1005"), "10uF",
     {"Dielectric": "X5R", "Voltage": "6.3V"}, False),
    # a resistor's stated power over its case's rating, and its twin
    ("R1", RES.format("0603", "1608"), "10k 1W", {}, True),
    ("R1", RES.format("0603", "1608"), "10k", {"Power": "1/4W"}, False),
])
def test_passive_case_limit(tmp_path, ref, fpid, value, props, hit):
    viols, facts = run(board(tmp_path, footprint(ref, fpid, value, props)))
    assert facts["case_limits_judged"] == 1
    got = [v for v in viols if v["kind"] == "passive_case_limit"]
    assert len(got) == (1 if hit else 0), viols
    if hit:
        assert got[0]["severity"] == "warning"
        assert "reference/case_limits.yaml" in got[0]["msg"]
        assert ("Yageo" in got[0]["msg"]) and (" p" in got[0]["msg"])


@pytest.mark.parametrize("ref,fpid,value,props", [
    ("C1", "Capacitor_SMD:CP_Elec_6.3x5.4", "100uF", {}),     # electrolytic
    ("C1", "Capacitor_Tantalum_SMD:CP_EIA-3216-18_Kemet-A", "100uF", {}),
    ("C1", CAP.format("0402", "1005"), "100uF Y5V", {}),      # no chart rows
    ("C1", "Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm", "100uF", {}),
    ("R1", RES.format("0603", "1608"), "10k", {}),            # no power stated
    ("C1", CAP.format("0402", "1005"), "GENERIC_C_0402", {}),  # no value
    ("C1", CAP.format("0402", "1005"), "~", {}),
    ("C1", CAP.format("0402", "1005"), "C_100u_1u_0402", {}),  # two values
])
def test_passive_case_limit_not_judged(tmp_path, ref, fpid, value, props):
    viols, facts = run(board(tmp_path, footprint(ref, fpid, value, props)))
    assert facts["case_limits_judged"] == 0
    assert not [v for v in viols if v["kind"] == "passive_case_limit"]


def test_case_limit_table_is_cited():
    data = case_limits.load()
    assert data["caps"] and data["res"]
    for *_, cite in data["caps"]:
        assert cite["doc"] and cite["page"] and cite["quote"] \
            and cite["sha256"]
    for case, rows in data["res"].items():
        assert all(w > 0 and c["page"] for w, c in rows), case


# ------------------------------- flash and diode makers, generic names (#1206)

SO8N = "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"
SO8W = "Package_SO:SOIC-8_5.23x5.23mm_P1.27mm"


@pytest.mark.parametrize("mpn,fpid,pads,hit", [
    # Winbond SN is the 150 mil SOIC-8, SS the 208 mil one
    ("W25Q80DVSNIG", SO8W, 8, "150 mil"),
    ("W25Q80DVSNIG", SO8N, 8, None),
    ("W25Q32JVSSIQ", SO8N, 8, "208 mil"),
    ("W25Q32JVSSIQ", SO8W, 8, None),
    ("W25Q128JVSIQ", SO8N, 8, "208 mil"),
    # GigaDevice T is SOP8 150 mil, S 208 mil
    ("GD25Q16CTIG", SO8W, 8, "150 mil"),
    ("GD25Q16CTIG", SO8N, 8, None),
    # Macronix M2I is the 208 mil SOP
    ("MX25L3233FM2I-08G", SO8N, 8, "208 mil"),
    ("MX25L3233FM2I-08G", SO8W, 8, None),
    # ISSI B is the 208 mil SOIC
    ("IS25LP064A-JBLE", SO8N, 8, "208 mil"),
    ("IS25LP064A-JBLE", SO8W, 8, None),
    # Diodes Inc: B140B is the SMB body, B140 the SMA
    ("B140B-13-F", "Diode_SMD:D_SMA", 2, "SMB"),
    ("B140B-13-F", "Diode_SMD:D_SMB", 2, None),
    # 1N5819HW is the SOD-123 body, not the SOD-323 one
    ("1N5819HW-7-F", "Diode_SMD:D_SOD-323", 2, "SOD-123"),
    ("1N5819HW-7-F", "Diode_SMD:D_SOD-123", 2, None),
])
def test_flash_and_diode_ordering_codes(tmp_path, mpn, fpid, pads, hit):
    pcb = board(tmp_path, footprint("U1", fpid, "x", {"MPN": mpn},
                                    pads=pads))
    viols, facts = run(pcb)
    assert facts["judged"] == 1, facts
    if hit is None:
        assert viols == []
    else:
        assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]
        assert hit in viols[0]["msg"], viols[0]["msg"]


def test_width_mil_rows_decode_to_mm():
    assert mpn_decode.decode("W25Q80DVSNIG")["desc"]["width"] == \
        pytest.approx(3.81)
    assert mpn_decode.decode("W25Q80DVSSIG")["desc"]["width"] == \
        pytest.approx(5.28)
    # a package letter the table has no row for is not decoded
    assert mpn_decode.decode("W25Q80DVSVIG") is None


def test_generic_jedec_name_offline(tmp_path):
    # 1N4007 is registered DO-41 but sold in SMA and SOD-123FL too: offline
    # a DO-41 footprint fits the one package known; anything else is not
    # judged, as another maker's body may fit
    pcb = board(tmp_path, footprint(
        "D1", "Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal", "1N4007",
        kind=THT, attr="through_hole"))
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 1
    pcb = board(tmp_path, footprint("D1", "Diode_SMD:D_SOD-123", "1N4007"))
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 0
    assert mpn_decode.decode("1N4007")["open"] is True


def test_generic_name_live_candidates(tmp_path):
    rows = [row("C2480", "1N5819", "DO-41"), row("C8598", "1N5819", "SMA")]
    # flexgrid D1: SOD-123F fits neither DO-41 nor SMA
    pcb = board(tmp_path, footprint("D1", "Diode_SMD:D_SOD-123F", "1N5819"))
    viols, facts = run(pcb, live=True, fetch=jlc(rows))
    assert [(v["kind"], v["severity"]) for v in viols] == [
        ("footprint_package_mismatch", "warning")]
    assert "DO-41" in viols[0]["msg"] and "SMA" in viols[0]["msg"]
    # its twin: SMA fits exactly one
    pcb = board(tmp_path, footprint("D1", "Diode_SMD:D_SMA", "1N5819"))
    viols, facts = run(pcb, live=True, fetch=jlc(rows))
    assert viols == [] and facts["judged"] == 1
    # a footprint that fits two of the packages sold is not judged
    rows2 = [row("C1", "1N5819", "SOD-123"), row("C2", "1N5819", "SOD-123F")]
    pcb = board(tmp_path, footprint("D1", "Diode_SMD:D_SOD-123F", "1N5819"))
    viols, facts = run(pcb, live=True, fetch=jlc(rows2))
    assert viols == [] and facts["judged"] == 0
    assert any("more than one" in k for k in facts["not_judged"])


def test_smaf_body_is_read_so_a_1n4007_is_judged(tmp_path):
    # flexgrid-v3 D4: JLC sells 1N4007 in DO-41, SMA, SMAF and SOD-123FL.
    # SMAF was taken for an SMA coax jack, so the name was never judged.
    assert pkgname.describe("SMAF")["family"] == "SMA"
    assert pkgname.describe("SMA-F")["family"] is None  # the coax jack
    rows = [row("C1", "1N4007", "DO-41"), row("C2", "1N4007", "SMA"),
            row("C3", "1N4007", "SMAF"), row("C4", "1N4007", "SOD-123FL")]
    # the fault: SOD-323 fits none of them
    pcb = board(tmp_path, footprint("D4", "Diode_SMD:D_SOD-323", "1N4007"))
    viols, facts = run(pcb, live=True, fetch=jlc(rows))
    assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]
    assert "SOD-123FL" in viols[0]["msg"]
    # its twin: SOD-123F is the SOD-123FL land, the one body that fits
    pcb = board(tmp_path, footprint("D4", "Diode_SMD:D_SOD-123F", "1N4007"))
    viols, facts = run(pcb, live=True, fetch=jlc(rows))
    assert viols == [] and facts["judged"] == 1


def test_value_cut_short_of_its_ordering_code_is_not_judged(tmp_path):
    # #1211: TPS2552D is TPS2552DBVR with its ending dropped, not TI's D
    # SOIC; the full code on the same footprint is judged and passes
    sot = "Package_TO_SOT_SMD:SOT-23-6"
    pcb = board(tmp_path, footprint("U1", sot, "TPS2552D", pads=6))
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 0
    assert "the Value may be an ordering code cut short" in facts["not_judged"]
    assert mpn_decode.decode("TPS2552D")["cut"] is True
    pcb = board(tmp_path, footprint("U1", sot, "TPS2552DBVR", pads=6))
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 1
    # an MPN field naming the D part is still judged: TI sells SN74HC595D
    pcb = board(tmp_path, footprint("U1", SOIC16, "x",
                                    {"MPN": "SN74HC595D"}, pads=16))
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 1


@pytest.mark.parametrize("ref,fpid,value,props,pads,hit", [
    # the case a passive's Value names against its footprint: a planted
    # 0402 Value on an 0603 footprint, and its quiet twin
    ("C1", CAP.format("0603", "1608"), "C_0.1u_0402_10V_10%", {}, SMD, True),
    ("C1", CAP.format("0402", "1005"), "C_0.1u_0402_10V_10%", {}, SMD, False),
    ("R1", RES.format("0805", "2012"), "10k 0603", {}, SMD, True),
    ("R1", "Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder",
     "10k 0805", {}, SMD, False),
    # a Package field, and a chip case named on a through-hole footprint
    ("C2", CAP.format("1206", "3216"), "10uF", {"Package": "0805"}, SMD,
     True),
    ("R2", "Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal",
     "R_1k_0603", {}, THT, True),
])
def test_value_case_against_footprint(tmp_path, ref, fpid, value, props,
                                      pads, hit):
    viols, facts = run(board(tmp_path, footprint(
        ref, fpid, value, props, kind=pads,
        attr="smd" if pads is SMD else "through_hole")))
    got = [v for v in viols if v["kind"] == "footprint_package_mismatch"]
    assert facts["judged"] == 1 and not facts["not_judged"], facts
    assert len(got) == (1 if hit else 0), viols
    if hit:
        assert got[0]["severity"] == "warning"
        assert got[0]["part_from"] in ("Value", "Package field")


@pytest.mark.parametrize("ref,fpid,value", [
    ("R1", RES.format("1206", "3216"), "1206"),      # a bare number: ohms
    ("R1", RES.format("0603", "1608"), "10k"),       # no case named
    ("C1", "Capacitor_SMD:CP_Elec_6.3x5.4", "C_10u_0805"),  # no case read
    ("L1", "Inductor_SMD:L_0805_2012Metric", "L_1u_0603"),  # not a C or R
])
def test_value_case_not_judged(tmp_path, ref, fpid, value):
    viols, facts = run(board(tmp_path, footprint(ref, fpid, value)))
    assert viols == [] and facts["judged"] == 0, (viols, facts)
    assert facts["not_judged"] == {"no part number on the footprint": 1}


def test_case_limit_counts_as_judged(tmp_path):
    # no part number, no case in the Value: the value held to its case is
    # a judgment of the part's package all the same
    viols, facts = run(board(tmp_path, footprint(
        "C1", CAP.format("0402", "1005"), "100uF")))
    assert facts["judged"] == 1 and facts["case_limits_judged"] == 1
    assert [v["kind"] for v in viols] == ["passive_case_limit"]
    assert facts["parts"][0]["from"] == "case limits"


# ------------------------------------------------- the part's own record

def part_record(tmp_path, mpn, package=None, **extra):
    """A datasheet_extract record parts/<MPN>.json beside the board."""
    rec = {"mpn": mpn, **({"package": package} if package else {}), **extra}
    (tmp_path / f"{mpn}.json").write_text(json.dumps(rec), encoding="utf-8")


FK_E = ("Panasonic FK SMD aluminium electrolytic, size code E: can dia 8.0 "
        "+-0.5, L 6.2 +-0.3, seat plate A = B 8.3 +-0.2")
FK_D8 = ("Panasonic FK SMD aluminium electrolytic, size code D8: can dia "
         "6.3 +-0.5, L 7.7 +-0.3, seat plate A = B 6.6 +-0.2")
CAN = "Capacitor_SMD:CP_Elec_6.3x7.7"


def test_part_record_body_judges_a_maker_no_table_knows(tmp_path):
    # #1366, haos-voice C715-C718: EEE-FK1E101P had no LCSC field and
    # Panasonic was not in mpn_packages.yaml (#1393 has since added FK, so
    # a made-up MPN stands in); its record says the 8 mm E can, its
    # footprint is the 6.3 mm D8 one
    part_record(tmp_path, "CAN-E8", FK_E)
    pcb = board(tmp_path, footprint("C715", CAN, "100u",
                                    {"MPN": "CAN-E8",
                                     "Manufacturer": "Acme"}))
    viols, facts = run(pcb)
    assert facts["judged"] == 1 and len(viols) == 1, facts
    v = viols[0]
    assert v["severity"] == "error" and v["refs"] == ["C715"]
    assert v["kind"] == "footprint_package_mismatch"
    assert "CAN-E8.json" in v["msg"] and "can dia 8.0" in v["msg"]
    assert "diameter is 8 mm (+-0.5), the footprint's 6.3 mm" in v["msg"]


def test_part_record_body_that_fits_is_quiet(tmp_path):
    # the quiet twin: the D8 part (EEE-FK1E101XP's can) on the same
    # footprint
    part_record(tmp_path, "CAN-D8", FK_D8)
    pcb = board(tmp_path, footprint("C715", CAN, "100u",
                                    {"MPN": "CAN-D8"}))
    viols, facts = run(pcb)
    assert viols == [] and facts["judged"] == 1, facts
    assert "CAN-D8.json" in facts["parts"][0]["from"]


def test_part_record_can_of_another_height_is_a_warning(tmp_path):
    part_record(tmp_path, "CAP-LOW", "SMD electrolytic, can dia 6.3 +-0.5, "
                "L 5.4 +-0.3")
    viols, _ = run(board(tmp_path, footprint("C1", CAN, "47u",
                                             {"MPN": "CAP-LOW"})))
    assert [v["severity"] for v in viols] == ["warning"]
    assert "height is 5.4 mm" in viols[0]["msg"]


@pytest.mark.parametrize("fpid,hit", [
    ("Capacitor_SMD:C_0603_1608Metric", True),
    ("Capacitor_SMD:C_0402_1005Metric", False),
])
def test_part_record_chip_body_against_chip_footprint(tmp_path, fpid, hit):
    part_record(tmp_path, "GRM155R71C104KA88D",
                "Murata GRM15 size, 1005M (0402): L 1.0 +/-0.05 x W 0.5 "
                "+/-0.05 x T 0.5 +/-0.05 mm")
    viols, facts = run(board(tmp_path, footprint(
        "C1", fpid, "100n", {"MPN": "GRM155R71C104KA88D"})))
    assert facts["judged"] == 1
    assert bool(viols) == hit
    if hit:
        assert viols[0]["severity"] == "error"
        assert "length is 1 mm (+-0.05), the footprint's 1.6 mm" \
            in viols[0]["msg"]


def test_part_record_found_by_value_is_a_warning(tmp_path):
    # a part number in the Value (a D, Q or U's) may name a variant it
    # does not spell
    part_record(tmp_path, "150060GS75000", "0603 (1608 metric) SMT chip "
                "LED: body 1.6 +-0.1 x 0.8 +-0.1 mm, 0.7 +-0.1 mm high")
    viols, facts = run(board(tmp_path, footprint(
        "D1", "LED_SMD:LED_0805_2012Metric", "150060GS75000")))
    assert [v["severity"] for v in viols] == ["warning"], facts


@pytest.mark.parametrize("package,fpid,why", [
    ("Hirose DM3AT microSD push-push card socket", CAN,
     "the part record gives no body that is read"),
    ("QFN28 5 x 5 mm, 0.5 mm pitch", CAN,
     "the part record gives no body that is read"),
    (FK_E, "Connector:Some_Socket", "the footprint's name gives no body"),
    (FK_E, "Capacitor_SMD:C_0805_2012Metric",
     "the part record's body and the footprint's are not the same kind"),
])
def test_part_record_not_judged(tmp_path, package, fpid, why):
    part_record(tmp_path, "P1", package)
    viols, facts = run(board(tmp_path, footprint("C1", fpid, "x",
                                                 {"MPN": "P1"})))
    assert viols == [] and facts["judged"] == 0
    assert facts["not_judged"] == {why: 1}, facts


def test_no_part_record_keeps_the_old_reason(tmp_path):
    part_record(tmp_path, "OTHER", FK_E)
    _, facts = run(board(tmp_path, footprint("C1", CAN, "x",
                                             {"MPN": "CAN-E8"})))
    assert facts["judged"] == 0
    assert list(facts["not_judged"]) == [
        "an MPN is looked up only with --live"]


def test_grounding_and_recordless_files_are_not_part_records(tmp_path):
    (tmp_path / "X.grounding.json").write_text(json.dumps(
        {"mpn": "X", "package": FK_E}), encoding="utf-8")
    (tmp_path / "notes.json").write_text(json.dumps(["a list"]),
                                         encoding="utf-8")
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    part_record(tmp_path, "Y", FK_E, lcsc="C99")
    recs = cfp.part_records(tmp_path / "parts.json")
    assert set(recs) == {"y", "c99"}
    assert recs["c99"][0] == f"{tmp_path.name}/Y.json"


@pytest.mark.parametrize("rec,want", [
    ({"package": "can dia 8.0 +-0.5, L 6.2 +-0.3"},
     {"shape": "can", "dia": 8.0, "tol_dia": 0.5, "height": 6.2,
      "tol_height": 0.3}),
    ({"package": "Aluminium electrolytic SMD,D8xL10.5mm"},
     {"shape": "can", "dia": 8.0, "height": 10.5, "tol_dia": None}),
    ({"package": "radial can, dia 8.0 x 6.2 L"},
     {"shape": "can", "dia": 8.0, "height": 6.2}),
    ({"package": "case D 10 mm"}, {"shape": "can", "dia": 10.0,
                                   "height": None}),
    ({"package": "BLM15: 1.0 +-0.05 long x 0.5 +-0.05 wide x 0.5 high"},
     {"shape": "box", "length": 1.0, "width": 0.5, "tol_width": 0.05}),
    ({"package": "chip LED: body 0.8 +-0.1 x 1.6 +-0.1 mm, 0.7 high"},
     {"shape": "box", "length": 1.6, "width": 0.8, "tol_length": 0.1}),
    ({"package": "x", "body_mm": {"dia": 5, "height": 5.4, "tol_mm": 0.2}},
     {"shape": "can", "dia": 5.0, "height": 5.4, "tol_dia": 0.2}),
    ({"body_mm": {"length": 2.0, "width": 1.25}},
     {"shape": "box", "length": 2.0, "width": 1.25, "tol_length": None}),
    ({"package": "QFN28 5 x 5 mm"}, None),
    ({"package": "PQFN body 3.2 x 2.5 x 0.75 mm"}, None),
    ({"package": "SOT-23-5 (DBV0005A)"}, None),
    ({"body_mm": {"dia": "big"}}, None),
])
def test_record_body_forms(rec, want):
    got = cfp.record_body(rec)
    if want is None:
        assert got is None, got
    else:
        assert got and {k: got[k] for k in want} == want, got


@pytest.mark.parametrize("fpid,want", [
    ("aiee:CP_Elec_6.3x7.7", {"shape": "can", "dia": 6.3, "height": 7.7}),
    ("Capacitor_THT:CP_Radial_D8.0mm_P3.50mm",
     {"shape": "can", "dia": 8.0, "height": None}),
    ("Resistor_SMD:R_0805_2012Metric",
     {"shape": "box", "length": 2.0, "width": 1.25, "chip": "0805"}),
    ("Package_TO_SOT_SMD:SOT-23-5", None),
])
def test_footprint_body(fpid, want):
    assert cfp.footprint_body(fpid) == want


def test_run_reads_part_records_from_the_parts_dir(tmp_path):
    parts = tmp_path / "parts"
    parts.mkdir()
    part_record(parts, "CAN-E8", FK_E)
    pcb = board(tmp_path, footprint("C715", CAN, "100u",
                                    {"MPN": "CAN-E8"}))
    rep, _ = cfp.run(["--pcb", str(pcb), "--parts", str(parts),
                      "--cache", ""])
    assert [v["refs"] for v in rep["violations"]] == [["C715"]]


# ------------------------------------------------- an ordering code's can

@pytest.mark.parametrize("mpn,fpid,hit", [
    # #1393: EEE-FK1E101P is the 8 x 6.2 mm E can, not the 6.3 x 7.7 mm D8
    ("EEE-FK1E101P", "Capacitor_SMD:CP_Elec_6.3x7.7", "error"),
    # the quiet twins: the E part on its own can, the D8 part on the D8 one
    ("EEE-FK1E101P", "Capacitor_SMD:CP_Elec_8x6.2", None),
    ("EEE-FK1E101XP", "Capacitor_SMD:CP_Elec_6.3x7.7", None),
    # an 8 mm can of the wrong height sits on the same land: a warning
    ("EEE-FK1E101P", "Capacitor_SMD:CP_Elec_8x10.5", "warning"),
])
def test_fk_ordering_code_names_the_can(tmp_path, mpn, fpid, hit):
    viols, facts = run(board(tmp_path, footprint(
        "C715", fpid, "100u", {"MPN": mpn, "Manufacturer": "Panasonic"})))
    assert facts["judged"] == 1, facts
    assert [v["severity"] for v in viols] == ([hit] if hit else []), viols
    if hit:
        msg = viols[0]["msg"]
        assert "reference/mpn_packages.yaml" in msg and "p4" in msg, msg
        assert ("diameter is 8 mm" if hit == "error" else
                "height is 6.2 mm") in msg, msg


def test_fk_can_size_decoded():
    assert mpn_decode.decode("EEE-FK1E101P")["desc"]["can"] == (8.0, 6.2)
    assert mpn_decode.decode("EEEFK1E101XP")["desc"]["can"] == (6.3, 7.7)
    # size C: page 2 gives its diameter, no cited row its height
    assert mpn_decode.decode("EEE-FK1V220R")["desc"]["can"] == (5.0, None)


@pytest.mark.parametrize("mpn", [
    "EEE-FK1E101V",   # the vibration-proof part: another can, no row
    "EEE-FK1A101P",   # 10 V, not on the page 4 list
    "EEE-FK1E101",    # the suffix cut off
])
def test_fk_part_with_no_row_is_not_judged(tmp_path, mpn):
    assert mpn_decode.decode(mpn) is None
    viols, facts = run(board(tmp_path, footprint(
        "C1", CAN, "100u", {"MPN": mpn})))
    assert viols == [] and facts["judged"] == 0, facts


def test_fk_on_a_footprint_with_no_can_is_not_judged(tmp_path):
    viols, facts = run(board(tmp_path, footprint(
        "C1", "Capacitor_SMD:C_1206_3216Metric", "100u",
        {"MPN": "EEE-FK1E101P"})))
    assert viols == [] and facts["judged"] == 0
    assert facts["not_judged"] == {
        "the footprint's name gives no can size": 1}, facts


# ---------------------------------------------------------------- --land
# what land_batch.py read for the board's parts (lib/landing.py): a part it
# kept is held to the package it landed, one it refused as a misfit is
# judged against the maker listings it read

import landing  # noqa: E402


def land_dir(tmp_path, parts=(), ext=None):
    d = tmp_path / "land"
    (d / "ext").mkdir(parents=True)
    (d / "report.json").write_text(json.dumps({"parts": list(parts)}),
                                   encoding="utf-8")
    for stem, rec in (ext or {}).items():
        (d / "ext" / f"{stem}.json").write_text(json.dumps(rec), encoding="utf-8")
    return landing.Landing(d)


def run_landed(pcb, land, live=False, fetch=None):
    recs = cfp.Records({}, {}, live, None, fetch, refs={}, land=land)
    return cfp.check(pcb, recs)


@pytest.mark.parametrize("value,want", [
    ("LDO, AP2112K-3.3", "AP2112K-3.3"),
    ("Op Amp, MCP6002-I/SN", "MCP6002-I/SN"),
    ("100nF, 50V", ""),            # a component value, not a part number
    ("3.3V, 500mA", ""),           # the "type word" has a digit
    ("LDO AP2112K-3.3", ""),       # no comma: Value read as before
    ("Cap, 10uF", ""),
])
def test_typed_value(value, want):
    assert landing.typed_value(value) == want


def test_typed_value_part_number_is_looked_up(tmp_path):
    # planted: "LDO, AP2112K-3.3" on SOT-23 pads, JLC lists it SOT-23-5;
    # before, the comma left the footprint "no part number"
    fetch = jlc([row("C51118", "AP2112K-3.3", "SOT-23-5")])
    bad = board(tmp_path, footprint("U1", "Package_TO_SOT_SMD:SOT-23",
                                     "LDO, AP2112K-3.3", pads=3))
    viols, _ = run(bad, live=True, fetch=fetch)
    assert "AP2112K-3.3" in fetch.asked
    assert [(v["kind"], v["severity"]) for v in viols] == [
        ("footprint_package_mismatch", "warning")]
    # quiet twin: the same Value on SOT-23-5 pads
    ok = board(tmp_path, footprint("U1", "Package_TO_SOT_SMD:SOT-23-5",
                                   "LDO, AP2112K-3.3", pads=5))
    viols, facts = run(ok, live=True, fetch=fetch)
    assert viols == [] and facts["judged"] == 1


AP_EXT = {"AP2112K-3.3": {"mpn": "AP2112K-3.3TRG1", "lcsc": "C51118",
                          "source_pdf": "AP2112.pdf",
                          "land_pattern": {"package": "SOT-23-5", "pad_count": 5}}}


def test_landed_package_judges_a_footprint_with_no_part_number_field(tmp_path):
    # planted: no MPN or LCSC field, JLC asked nothing; landing kept
    # AP2112K-3.3 as a SOT-23-5 from its datasheet, the footprint is SOT-23
    land = land_dir(tmp_path, [{"key": "mpn:AP2112K-3.3", "status": "kept"}],
                    AP_EXT)
    bad = board(tmp_path, footprint("U1", "Package_TO_SOT_SMD:SOT-23",
                                    "LDO, AP2112K-3.3", pads=3))
    fetch = jlc([])
    viols, facts = run_landed(bad, land, live=True, fetch=fetch)
    assert [(v["kind"], v["severity"]) for v in viols] == [
        ("footprint_package_mismatch", "warning")]  # keyed by the Value
    assert "ext/AP2112K-3.3.json" in viols[0]["msg"]
    assert fetch.asked == [] and facts["judged"] == 1
    ok = board(tmp_path, footprint("U1", "Package_TO_SOT_SMD:SOT-23-5",
                                   "LDO, AP2112K-3.3", pads=5))
    viols, facts = run_landed(ok, land, live=True, fetch=fetch)
    assert viols == [] and facts["judged"] == 1


def test_landing_wins_over_a_jlc_lookup_that_disagrees(tmp_path):
    # JLC's row for the name says SOT-23 (another maker's part of the
    # name); landing read the bought part's datasheet: SOT-23-5 pads quiet
    land = land_dir(tmp_path, [{"key": "mpn:AP2112K-3.3", "status": "kept"}],
                    AP_EXT)
    fetch = jlc([row("C9", "AP2112K-3.3", "SOT-23-3")])
    pcb = board(tmp_path, footprint("U1", "Package_TO_SOT_SMD:SOT-23-5",
                                    "AP2112K-3.3", pads=5))
    viols, _ = run(pcb, live=True, fetch=fetch)
    assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]
    viols, facts = run_landed(pcb, land, live=True, fetch=fetch)
    assert viols == [] and facts["judged"] == 1


def test_landing_not_kept_or_package_not_read_is_looked_up_as_before(tmp_path):
    ext = {"AP2112K-3.3": {**AP_EXT["AP2112K-3.3"],
                           "land_pattern": {"package": "SMD,3x3mm"}}}
    fetch = jlc([row("C51118", "AP2112K-3.3", "SOT-23-5")])
    pcb = board(tmp_path, footprint("U1", "Package_TO_SOT_SMD:SOT-23",
                                    "AP2112K-3.3", pads=3))
    for parts, ex in (([{"key": "mpn:AP2112K-3.3", "status": "refused"}], AP_EXT),
                      ([{"key": "mpn:AP2112K-3.3", "status": "kept"}], ext)):
        viols, _ = run_landed(pcb, land_dir(tmp_path / str(len(fetch.asked)),
                                            parts, ex), live=True, fetch=fetch)
        assert [v["kind"] for v in viols] == ["footprint_package_mismatch"]
        assert "landing" not in viols[0]["msg"]


def _misfit(listings):
    return [{"key": "mpn:AD724", "status": "refused",
             "gate": "other:suffix_footprint_misfit",
             "why": "1 maker listing read by its part-number grammar, none "
                    "in a package its footprint fits", "listings": listings}]


AD724_SOIC = [{"mpn": "AD724JRZ", "lcsc": "C33", "package": "SOIC-16-300mil",
               "by": "name"}]


def test_misfit_gate_is_a_finding(tmp_path):
    # planted: AD724 on TSSOP-16 pads, every maker listing an SOIC
    # (land_batch refused it: other:suffix_footprint_misfit); before, it
    # was only a landing blocker and this check skipped it
    land = land_dir(tmp_path, _misfit(AD724_SOIC))
    bad = board(tmp_path, footprint("U1", "Package_SO:TSSOP-16_4.4x5mm_P0.65mm",
                                    "AD724", pads=16))
    viols, facts = run_landed(bad, land)
    assert [(v["kind"], v["severity"]) for v in viols] == [
        ("footprint_package_mismatch", "error")]
    assert viols[0]["listings"] == ["AD724JRZ (C33, SOIC-16-300mil)"]
    assert "suffix_footprint_misfit" in viols[0]["msg"]
    assert facts["judged"] == 1
    # quiet twin: the same part on SOIC pads
    ok = board(tmp_path, footprint("U1", "Package_SO:SOIC-16W_7.5x10.3mm_P1.27mm",
                                   "AD724", pads=16))
    viols, facts = run_landed(ok, land)
    assert viols == [] and facts["judged"] == 1


@pytest.mark.parametrize("listings", [
    [],                                                       # none written
    [{**AD724_SOIC[0], "package": "MSOP-16", "by": "vague"}],  # land open
    [{**AD724_SOIC[0], "by": "drawing", "drawing": "R-16", "off": {}}],
])
def test_misfit_not_firm_is_not_a_finding(tmp_path, listings):
    land = land_dir(tmp_path, _misfit(listings))
    pcb = board(tmp_path, footprint("U1", "Package_SO:TSSOP-16_4.4x5mm_P0.65mm",
                                    "AD724", pads=16))
    viols, _ = run_landed(pcb, land)
    assert viols == []


def test_misfit_drawing_listing_cites_what_is_off(tmp_path):
    fpid = "Package_SO:TSSOP-16_4.4x5mm_P0.65mm"
    li = [{**AD724_SOIC[0], "by": "drawing", "drawing": "R-16",
           "off": {fpid: "pitch 0.65 mm, the drawing's 1.27 mm"}}]
    land = land_dir(tmp_path, _misfit(li))
    viols, _ = run_landed(board(tmp_path, footprint("U1", fpid, "AD724",
                                                    pads=16)), land)
    assert len(viols) == 1 and "the drawing's 1.27 mm" in viols[0]["msg"]


# ---------------------------------------------------------------- dielectric
# #1588: a capacitor's dielectric as the design states it against the part
# bought

C0603 = "Capacitor_SMD:C_0603_1608Metric"


def diel_hits(viols):
    return [v for v in viols if v["kind"] == "dielectric_mismatch"]


@pytest.mark.parametrize("mpn,want", [
    ("GRM188R71H104KA93D", "X7R"),        # Murata R7
    ("GRM1555C1H101JA01D", "C0G"),        # Murata 5C
    ("GRM188R61A106KE69D", "X5R"),        # Murata R6
    ("CL10A106KP8NNNC", "X5R"),           # Samsung A
    ("CL21B105KBFNNNE", "X7R"),           # Samsung B
    ("CL05C101JB5NNNC", "C0G"),           # Samsung C
    ("C0603C104K5RACTU", "X7R"),          # KEMET R
    ("C0402C101J5GACTU", "C0G"),          # KEMET G
    ("0603YC104KAT2A", "X7R"),            # AVX C
    ("0603B104K500NT", "X7R"),            # Fenghua B
    ("0402CG101J500NT", "C0G"),           # Fenghua CG
    ("CC0603KRX7R9BB104", "X7R"),         # Yageo: the name in it
    ("C1608X5R1A106M080AC", "X5R"),       # TDK: the name in it
    ("CC0402JRNPO9BN101", "C0G"),         # NPO read as C0G
    ("10uF", None), ("RC0603FR-0710KL", None), ("", None),
])
def test_dielectric_from_mpn(mpn, want):
    assert cfp.dielectric_from_mpn(mpn) == want


def test_dielectric_of_text():
    assert cfp.dielectric_of("100nF 50V X7R 0603") == {"X7R"}
    assert cfp.dielectric_of("C0G/NP0 50 V") == {"C0G"}
    assert cfp.dielectric_of("1n_NPO") == {"C0G"}
    assert cfp.dielectric_of("X5R or X7R") == {"X5R", "X7R"}
    assert cfp.dielectric_of("SX7R7") == set()  # inside a longer word


def test_value_dielectric_against_the_record_description(tmp_path):
    pcb = board(tmp_path, footprint("C1", C0603, "10u X7R", {"LCSC": "C19702"}),
                parts=[{"lcsc": "C19702", "package": "0603",
                        "description": "10uF 10V X5R ±10% 0603"}])
    viols, facts = run(pcb)
    got = diel_hits(viols)
    assert len(got) == 1 and got[0]["severity"] == "warning"
    assert got[0]["refs"] == ["C1"] and got[0]["bought"] == "X5R"
    assert "X7R" in got[0]["msg"] and "Fix:" in got[0]["msg"]
    assert facts["dielectrics_judged"] == 1


def test_matching_dielectric_is_quiet_and_counted(tmp_path):
    pcb = board(tmp_path, footprint("C1", C0603, "1n C0G", {"LCSC": "C1588"}),
                parts=[{"lcsc": "C1588", "package": "0603",
                        "description": "1nF 50V NP0 ±5% 0603"}])
    viols, facts = run(pcb)
    assert not diel_hits(viols) and facts["dielectrics_judged"] == 1


def test_parts_json_attribute_and_value(tmp_path):
    # the row's value says C0G; the record's Temperature Coefficient X7R
    pcb = board(tmp_path, footprint("C3", C0603, "100n"),
                parts=[{"refdes": ["C3"], "lcsc": "C14663", "mpn": "100nF",
                        "value": "100nF C0G", "package": "0603",
                        "attributes": [{"name": "Temperature Coefficient",
                                        "value": "X7R"}]}])
    got = diel_hits(run(pcb)[0])
    assert len(got) == 1 and got[0]["bought"] == "X7R"
    assert got[0]["stated"][0]["where"] == "parts.json value"
    assert "Temperature Coefficient" in got[0]["bought_from"]


def test_sheets_md_row(tmp_path):
    arch = tmp_path / "architecture"
    arch.mkdir()
    (arch / "sheets.md").write_text(
        "| Ref | Value | Part |\n|---|---|---|\n"
        "| C7, C8 | 1 nF | C0G/NP0 50 V 0603 |\n"
        "| C1-C3 | 1 uF | X7R 25 V |\n"
        "| Decoupling | X5R | not refs |\n", encoding="utf-8")
    sheets = cfp.sheet_dielectrics(cfp.find_sheets_md(tmp_path / "b.kicad_pcb"))
    assert sheets["C8"][0] == "C0G" and sheets["C2"][0] == "X7R"
    assert set(sheets) == {"C7", "C8", "C1", "C2", "C3"}
    pcb = board(tmp_path,
                footprint("C7", C0603, "1n", {"MPN": "GRM188R71H102KA01D"}),
                footprint("C2", C0603, "1u", {"MPN": "CL10B105KA8NNNC"}))
    recs = cfp.Records({}, {}, False, None, sheets=sheets)
    viols, facts = cfp.check(pcb, recs)
    got = diel_hits(viols)
    assert [v["refs"] for v in got] == [["C7"]]
    assert "sheets.md" in got[0]["msg"] and facts["dielectrics_judged"] == 2


def test_mpn_field_beside_the_code(tmp_path):
    # the LCSC code bought is X5R; the MPN written beside it codes X7R
    pcb = board(tmp_path, footprint("C4", C0603, "4.7u",
                                    {"LCSC": "C19666",
                                     "MPN": "GRM188R71A475KE15D"}),
                parts=[{"lcsc": "C19666", "package": "0603",
                        "description": "4.7uF 10V X5R 0603"}])
    got = diel_hits(run(pcb)[0])
    assert len(got) == 1 and "MPN field" in got[0]["stated"][0]["where"]


@pytest.mark.parametrize("value,props,parts", [
    # no record of the code: nothing bought to compare
    ("10u X7R", {"LCSC": "C99999999"}, []),
    # a record that names no dielectric
    ("10u X7R", {"LCSC": "C19702"},
     [{"lcsc": "C19702", "package": "0603", "description": "10uF 0603"}]),
    # nothing stated
    ("10u", {"LCSC": "C19702"},
     [{"lcsc": "C19702", "package": "0603", "description": "10uF X5R 0603"}]),
    # a stated choice that includes the one bought
    ("10u X5R/X7R", {"LCSC": "C19702"},
     [{"lcsc": "C19702", "package": "0603", "description": "10uF X5R 0603"}]),
])
def test_dielectric_quiet(tmp_path, value, props, parts):
    viols, _ = run(board(tmp_path, footprint("C1", C0603, value, props),
                         parts=parts))
    assert not diel_hits(viols)


def test_resistor_is_not_read_for_a_dielectric(tmp_path):
    pcb = board(tmp_path, footprint("R1", "Resistor_SMD:R_0603_1608Metric",
                                    "10k X7R", {"MPN": "CL10A106KP8NNNC"}))
    viols, facts = run(pcb)
    assert not diel_hits(viols) and facts["dielectrics_judged"] == 0


def test_cli_reads_a_sheets_file(tmp_path):
    sh = tmp_path / "s.md"
    sh.write_text("| C1 | 10 uF | X7R |\n", encoding="utf-8")
    pcb = board(tmp_path, footprint("C1", C0603, "10u",
                                    {"MPN": "CL10A106KP8NNNC"}))
    out = tmp_path / "r.json"
    cfp.main(["--pcb", str(pcb), "--cache", "", "--sheets", str(sh),
              "--out", str(out)])
    rep = json.loads(out.read_text())
    kinds = [v["kind"] for v in rep["violations"]]
    assert "dielectric_mismatch" in kinds


def test_a_second_part_code_is_named(tmp_path):
    # the `LCSC` field, written last, is what bom_cpl orders (an X7R here);
    # the warning names the library's `LCSC Part` beside it too
    pcb = board(tmp_path,
                footprint("C7", C0603, "1nF 50V NP0",
                          {"LCSC Part": "C106246", "LCSC": "C106858"}),
                parts=[{"lcsc": "C106858", "package": "0603",
                        "description": "1uF 25V X7R ±10% 0603"}])
    got = diel_hits(run(pcb)[0])
    assert len(got) == 1 and got[0]["other_codes"] == ["C106246"]
    assert "C106246" in got[0]["msg"] and "stale" in got[0]["msg"]


def test_the_part_judged_is_the_part_ordered(tmp_path):
    # PCB-0022-A R12: a shared 0603 land keeps the code of the 5.1k it was
    # pulled for, and the 10k that is ordered comes after it. Reading the
    # first code gave 12 errors on a board whose order file is right.
    r12 = {"LCSC Part": "C23186", "LCSC": "C25804"}
    parts = [{"lcsc": "C23186", "package": "0603",
              "description": "100mW 5.1kΩ ±1% 0603"},
             {"lcsc": "C25804", "package": "0603",
              "description": "100mW 10kΩ ±1% 0603"}]
    r0603 = "Resistor_SMD:R_0603_1608Metric"
    pcb = board(tmp_path, footprint("R12", r0603, "10k", r12), parts=parts)
    assert cfp.bom_cpl.board_lcsc_map(pcb)["R12"]["lcsc"] == "C25804"
    assert not [v for v in run(pcb)[0] if v["kind"] == "lcsc_value_mismatch"]
    # planted: the order really is for the 5.1k
    bad = tmp_path / "bad"
    bad.mkdir()
    pcb = board(bad, footprint("R12", r0603, "10k",
                               {"LCSC Part": "C25804", "LCSC": "C23186"}),
                parts=parts)
    got = [v for v in run(pcb)[0] if v["kind"] == "lcsc_value_mismatch"]
    assert [v["lcsc"] for v in got] == ["C23186"]


# ------------------------------------- the value a part number spells

@pytest.mark.parametrize("ref, fpid, value, props, said", [
    # tenth list of planted faults: a 100 uH coil's number on a 10 uH place
    ("L1", "Inductor_SMD:L_1210_3225Metric", "10uH",
     {"MPN": "CBC3225T101KR"}, "is a 100 uH coil"),
    # a resistor's number on a capacitor, as one of our boards had it
    ("C1", "Capacitor_SMD:C_0402_1005Metric", "10uF",
     {"MPN": "0402WGF1003TCE"}, "resistor"),
    ("C1", "Capacitor_SMD:C_0603_1608Metric", "100nF",
     {"MPN": "CL10A106MP8NNNC"}, "is a 10 uF capacitor"),
    ("R1", "Resistor_SMD:R_0402_1005Metric", "10k",
     {"MPN": "RC0402JR-07100RL"}, "resistor")])
def test_part_number_of_another_value(tmp_path, ref, fpid, value, props, said):
    hits = [v for v in run(board(tmp_path, footprint(ref, fpid, value, props)))[0]
            if v["kind"] == "mpn_value_mismatch"]
    assert [(v["refs"], v["severity"]) for v in hits] == [([ref], "error")]
    assert said in hits[0]["msg"] and "MPN field" in hits[0]["msg"]


@pytest.mark.parametrize("ref, fpid, value, mpn", [
    ("L1", "Inductor_SMD:L_1210_3225Metric", "10uH", "CBC3225T100KR"),
    ("L1", "Inductor_SMD:L_1210_3225Metric", "10uH", "SOMECOIL-101"),
    ("C1", "Capacitor_SMD:C_0603_1608Metric", "C_10u_0603", "CL10A106MP8NNNC"),
    # a bare figure has no unit, and a 0 ohm link can sit on a coil's place
    ("C1", "Capacitor_SMD:C_0603_1608Metric", "100", "CL10A106MP8NNNC"),
    ("L1", "Inductor_SMD:L_0402_1005Metric", "10nH", "0402WGF0000TCE"),
    ("R1", "Resistor_SMD:R_0402_1005Metric", "49.9", "0402WGF499JTCE")])
def test_part_number_of_the_same_value_or_unread(tmp_path, ref, fpid, value, mpn):
    got = run(board(tmp_path, footprint(ref, fpid, value, {"MPN": mpn})))[0]
    assert not [v for v in got if v["kind"] == "mpn_value_mismatch"]
