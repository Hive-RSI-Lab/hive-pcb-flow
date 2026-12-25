"""check_usb_phy (issue #315): a USB device's PHY needs, from the vendor's
own document, on synthetic netlists."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))

import check_usb_phy  # noqa: E402
import verify_all  # noqa: E402

from test_antenna_straps import _netlist  # noqa: E402


def _run(tmp_path, comps, nets):
    pcb = _netlist(tmp_path, comps, nets)
    payload, _ = check_usb_phy.run(["--pcb", str(pcb), "--netlist",
                                    str(tmp_path / "s.net")])
    return payload


def _kinds(payload):
    return sorted(v["kind"] for v in payload["violations"])


def _micro(phy, dp_pin, dm_pin, series=None, pullup=None, rail="+3V3"):
    """A micro-B J1 to `phy`: series {line: (ref, value)}, pullup
    (ref, value) on D+ to `rail`."""
    series = series or {}
    comps = {"J1": "USB_micro", "U1": phy}
    nets = {"+3V3": [("U1", "1", "VDD_1")], "GND": [("U1", "2", "VSS_2"),
                                                    ("J1", "5", "GND_5")],
            "VBUS": [("J1", "1", "VBUS_1")]}
    for line, jpin, upin in (("D+", "3", dp_pin), ("D-", "2", dm_pin)):
        net = f"/USB_{'DP' if line == 'D+' else 'DM'}"
        if line in series:
            ref, val = series[line]
            comps[ref] = val
            nets[net] = [("J1", jpin, f"{line}_{jpin}"), (ref, "1", "")]
            nets[net + "_U"] = [(ref, "2", ""), ("U1", upin[0], upin[1])]
        else:
            nets[net] = [("J1", jpin, f"{line}_{jpin}"),
                         ("U1", upin[0], upin[1])]
    if pullup:
        ref, val = pullup
        comps[ref] = val
        nets["/USB_DP"].append((ref, "1", ""))
        nets.setdefault(rail, []).append((ref, "2", ""))
    return comps, nets


F103 = ("STM32F103C8T6", ("33", "PA12_33"), ("32", "PA11_32"))


def test_f103_with_1k5_passes_and_without_fails(tmp_path):
    assert _kinds(_run(tmp_path, *_micro(F103[0], F103[1], F103[2],
                                         pullup=("R3", "1k5")))) == []
    p = _run(tmp_path, *_micro(F103[0], F103[1], F103[2]))
    assert _kinds(p) == ["usb_dp_pullup_missing"]
    assert "AN4879" in p["violations"][0]["msg"]


def test_f103_blue_pill_10k_and_5v_pullup_fail(tmp_path):
    p = _run(tmp_path, *_micro(F103[0], F103[1], F103[2],
                               pullup=("R3", "10k")))
    assert _kinds(p) == ["usb_dp_pullup_value"]
    assert "R3" in p["violations"][0]["refs"]
    p = _run(tmp_path, *_micro(F103[0], F103[1], F103[2],
                               pullup=("R3", "1k5"), rail="VBUS"))
    assert _kinds(p) == ["usb_dp_pullup_rail"]


def test_series_r_on_an_st_or_wch_phy_fails(tmp_path):
    p = _run(tmp_path, *_micro(F103[0], F103[1], F103[2],
                               series={"D+": ("R1", "22R"),
                                       "D-": ("R2", "22R")},
                               pullup=("R3", "1k5")))
    assert _kinds(p) == ["usb_series_r_unwanted"] * 2
    p = _run(tmp_path, *_micro("CH340C", ("5", "UD+_5"), ("6", "UD-_6"),
                               series={"D+": ("R1", "27R")}))
    assert _kinds(p) == ["usb_series_r_unwanted"]
    # 0 R is a short, not a series resistor
    p = _run(tmp_path, *_micro("CH340C", ("5", "UD+_5"), ("6", "UD-_6"),
                               series={"D+": ("R1", "0R")}))
    assert _kinds(p) == []


def test_extra_pullup_on_a_phy_with_its_own_warns(tmp_path):
    p = _run(tmp_path, *_micro("CH340B", ("5", "UD+_5"), ("6", "UD-_6"),
                               pullup=("R3", "1k5")))
    assert _kinds(p) == ["usb_dp_pullup_extra"]
    assert p["violations"][0]["severity"] == "warning"


def test_rp2040_needs_its_27r(tmp_path):
    rp = ("RP2040", ("47", "USB_DP_47"), ("46", "USB_DM_46"))
    p = _run(tmp_path, *_micro(*rp))
    assert _kinds(p) == ["usb_series_r_missing"] * 2
    p = _run(tmp_path, *_micro(*rp, series={"D+": ("R1", "27R"),
                                            "D-": ("R2", "27R")}))
    assert _kinds(p) == []
    p = _run(tmp_path, *_micro(*rp, series={"D+": ("R1", "47R"),
                                            "D-": ("R2", "27R")}))
    assert _kinds(p) == ["usb_series_r_value"]


def test_lpc_needs_33r_and_a_pullup(tmp_path):
    lpc = ("LPC11U35FBD48", ("29", "USB_DP_29"), ("30", "USB_DM_30"))
    p = _run(tmp_path, *_micro(*lpc, series={"D+": ("R1", "33R"),
                                             "D-": ("R2", "33R")},
                               pullup=("R3", "1k5")))
    assert _kinds(p) == []
    p = _run(tmp_path, *_micro(*lpc, pullup=("R3", "1k5")))
    assert _kinds(p) == ["usb_series_r_missing"] * 2


def test_esd_array_is_not_the_phy_and_unknown_ic_warns(tmp_path):
    comps, nets = _micro("CH340B", ("5", "UD+_5"), ("6", "UD-_6"))
    comps["U2"] = "USBLC6-2SC6"
    nets["/USB_DP"].append(("U2", "1", "I/O1_1"))
    nets["/USB_DM"].append(("U2", "3", "I/O2_3"))
    assert _kinds(_run(tmp_path, comps, nets)) == []
    p = _run(tmp_path, *_micro("FT232RL", ("15", "USBDP_15"),
                               ("16", "USBDM_16")))
    assert _kinds(p) == ["usb_phy_unknown"]


def _choked(phy, dp_pin, dm_pin, choke="DLW21HN900SQ2L", pins=None,
            pullup=None):
    """`_micro` with a 4-pad choke L1 between J1 and the PHY: pins
    {connector-side D+, PHY-side D+, connector-side D-, PHY-side D-},
    1/2/4/3 as hw-lab emc-lab's L501 (issue #647). The pull-up sits on the
    PHY side."""
    a, b, c, d = pins or ("1", "2", "4", "3")
    comps, nets = _micro(phy, dp_pin, dm_pin)
    comps["L1"] = choke
    nets["/USB_DP"] = [("J1", "3", "D+_3"), ("L1", a, "")]
    nets["/USB_DP_U"] = [("L1", b, ""), ("U1", dp_pin[0], dp_pin[1])]
    nets["/USB_DM"] = [("J1", "2", "D-_2"), ("L1", c, "")]
    nets["/USB_DM_U"] = [("L1", d, ""), ("U1", dm_pin[0], dm_pin[1])]
    if pullup:
        comps["R3"] = pullup
        nets["/USB_DP_U"].append(("R3", "1", ""))
        nets["+3V3"].append(("R3", "2", ""))
    return comps, nets


def test_a_known_choke_is_walked_through_to_the_phy(tmp_path):
    p = _run(tmp_path, *_choked(*F103, pullup="1k5"))
    assert _kinds(p) == []
    assert p["checked"][0]["phys"][0]["chokes"] == ["L1"]
    p = _run(tmp_path, *_choked(*F103, pullup="10k"))
    assert _kinds(p) == ["usb_dp_pullup_value"]
    rp = ("RP2040", ("47", "USB_DP_47"), ("46", "USB_DM_46"))
    assert _kinds(_run(tmp_path, *_choked(*rp))) == \
        ["usb_series_r_missing"] * 2


def test_an_unknown_choke_is_named_as_a_choke(tmp_path):
    p = _run(tmp_path, *_choked(*F103, choke="XYZ-CMC-90", pullup="10k"))
    assert _kinds(p) == ["usb_choke_unknown"]
    assert p["violations"][0]["refs"] == ["L1"]
    assert "windings" in p["violations"][0]["msg"]


def test_a_turned_choke_shorts_the_pair(tmp_path):
    """Turned 90 degrees on its footprint: D+ on 1, D- on 2 (one winding)."""
    p = _run(tmp_path, *_choked(*F103, pins=("1", "4", "2", "3"),
                                pullup="1k5"))
    assert _kinds(p) == ["usb_choke_shorts_pair"]
    assert p["violations"][0]["refs"] == ["J1", "L1"]


def test_dm_pullup_fails(tmp_path):
    comps, nets = _micro(F103[0], F103[1], F103[2], pullup=("R3", "1k5"))
    comps["R4"] = "1k5"
    nets["/USB_DM"].append(("R4", "1", ""))
    nets["+3V3"].append(("R4", "2", ""))
    assert _kinds(_run(tmp_path, comps, nets)) == ["usb_dm_pullup"]


def _typec(controller=None, rd=("5.1k", "5.1k"), dp2_open=False):
    comps = {"J1": "TYPE-C-31-M-12", "U8": "CH340B"}
    nets = {"GND": [("J1", "A1", "GND_A1")],
            "VBUS": [("J1", "A4", "VBUS_A4")],
            "/USB_DP": [("J1", "A6", "DP1_A6"), ("U8", "5", "UD+_5")],
            "/USB_DM": [("J1", "A7", "DN1_A7"), ("J1", "B7", "DN2_B7"),
                        ("U8", "6", "UD-_6")]}
    if dp2_open:
        nets["unconnected-(J1-DP2-PadB6)"] = [("J1", "B6", "DP2_B6")]
    else:
        nets["/USB_DP"].append(("J1", "B6", "DP2_B6"))
    for i, (jpin, upin) in enumerate((("A5", "7"), ("B5", "6"))):
        net = f"/CC{i + 1}"
        nets[net] = [("J1", jpin, f"CC{i + 1}_{jpin}")]
        if controller:
            comps["U1"] = controller
            nets[net].append(("U1", upin, f"CC{2 - i}_{upin}"))
        if rd and rd[i]:
            comps[f"R{10 + i}"] = rd[i]
            nets[net].append((f"R{10 + i}", "1", ""))
            nets["GND"].append((f"R{10 + i}", "2", ""))
    return comps, nets


def test_bare_typec_sink_needs_5k1_on_each_cc(tmp_path):
    assert _kinds(_run(tmp_path, *_typec())) == []
    p = _run(tmp_path, *_typec(rd=("5.1k", None)))
    assert _kinds(p) == ["usb_cc_rd_missing"]
    p = _run(tmp_path, *_typec(rd=("10k", "5.9k")))
    assert _kinds(p) == ["usb_cc_rd_tolerance", "usb_cc_rd_value"]


def _tied(rd="5.1k", to="GND", link=None):
    """The bare sink with CC1 and CC2 on one net and one resistor, or with
    a `link` part between two CC nets and the resistor on the first."""
    comps, nets = _typec(rd=(rd, None))
    nets["GND"].remove(("R10", "2", ""))
    nets[to].append(("R10", "2", ""))
    if link:
        ref, value = link
        comps[ref] = value
        nets["/CC1"].append((ref, "1", ""))
        nets["/CC2"].append((ref, "2", ""))
    else:
        nets["/CC1"] += nets.pop("/CC2")
    return comps, nets


def test_cc_pins_sharing_one_rd_fail(tmp_path):
    # #2232: one 5.1 k read right twice, and a marked cable gets no VBUS
    p = _run(tmp_path, *_tied())
    assert _kinds(p) == ["usb_cc_tied"]
    v = p["violations"][0]
    assert v["severity"] == "error" and v["refs"] == ["J1", "R10"]
    assert "CC1 and CC2 are joined (/CC1) and share R10" in v["msg"]
    # a source's one Rp for both pins, and a 0R between two CC nets
    assert _kinds(_run(tmp_path, *_tied("56k", "VBUS"))) == ["usb_cc_tied"]
    p = _run(tmp_path, *_tied(link=("R30", "0R")))
    assert _kinds(p) == ["usb_cc_tied"]
    # joined with no resistor at all is one finding, not two missing Rd
    comps, nets = _typec(rd=None)
    nets["/CC1"] += nets.pop("/CC2")
    assert _kinds(_run(tmp_path, comps, nets)) == ["usb_cc_tied"]


def test_cc_pins_not_joined_are_not_tied(tmp_path):
    # both open on a data-only port, two pads of one CC pin, and a solder
    # jumper that may be left open
    comps, nets = _typec(rd=None)
    for i, pin in ((1, "A5"), (2, "B5")):
        nets[f"unconnected-(J1-CC{i}-Pad{pin})"] = nets.pop(f"/CC{i}")
    assert "usb_cc_tied" not in _kinds(_run(tmp_path, comps, nets))
    comps, nets = _typec()
    nets["/CC1"].append(("J1", "A5B", "CC1_A5B"))
    assert "usb_cc_tied" not in _kinds(_run(tmp_path, comps, nets))
    p = _run(tmp_path, *_tied(link=("JP1", "SolderJumper_2_Open")))
    assert "usb_cc_tied" not in _kinds(p)


def test_ch224_internal_rd_and_doubled_rd(tmp_path):
    assert _kinds(_run(tmp_path, *_typec("CH224K", rd=None))) == []
    p = _run(tmp_path, *_typec("CH224A", rd=("5.1k", "5.1k")))
    assert _kinds(p) == ["usb_cc_rd_value"] * 2
    assert "parallel" in p["violations"][0]["msg"]
    # CH224D needs its two 5.1 k
    assert _kinds(_run(tmp_path, *_typec("CH224D", rd=None))) == \
        ["usb_cc_rd_missing"] * 2
    assert _kinds(_run(tmp_path, *_typec("CH224D"))) == []
    assert _kinds(_run(tmp_path, *_typec("HUSB238", rd=None))) == \
        ["usb_cc_unknown"] * 2


def test_source_port_with_rp_is_not_judged_as_a_sink(tmp_path):
    comps, nets = _typec(rd=None)
    for i in (1, 2):
        comps[f"R{20 + i}"] = "56k"
        nets[f"/CC{i}"].append((f"R{20 + i}", "1", ""))
        nets["VBUS"].append((f"R{20 + i}", "2", ""))
    assert _kinds(_run(tmp_path, comps, nets)) == []


def test_typec_dp_pins_not_joined_fail(tmp_path):
    p = _run(tmp_path, *_typec(dp2_open=True))
    assert _kinds(p) == ["usb_c_orientation"]


def test_power_only_typec_is_not_one_way_up(tmp_path):
    """#1573: a PD sink with all four D+/D- pins unconnected carries no
    data, so the join rule has nothing to judge; one side wired still
    fails."""
    comps, nets = _typec()
    del comps["U8"]
    del nets["/USB_DP"], nets["/USB_DM"]
    for pin, name in (("A6", "DP1"), ("B6", "DP2"), ("A7", "DN1"),
                      ("B7", "DN2")):
        nets[f"unconnected-(J1-{name}-Pad{pin})"] = [
            ("J1", pin, f"{name}_{pin}")]
    assert _kinds(_run(tmp_path, comps, nets)) == []
    # planted twin: A6/A7 wired to a PHY, B6/B7 left open
    comps["U8"] = "CH340B"
    del nets["unconnected-(J1-DP1-PadA6)"], nets["unconnected-(J1-DN1-PadA7)"]
    nets["/USB_DP"] = [("J1", "A6", "DP1_A6"), ("U8", "5", "UD+_5")]
    nets["/USB_DM"] = [("J1", "A7", "DN1_A7"), ("U8", "6", "UD-_6")]
    assert _kinds(_run(tmp_path, comps, nets)) == ["usb_c_orientation"] * 2


def test_cypd3177_is_its_own_rd(tmp_path):
    """Infineon 002-25383 Table 15: Rd and the dead-battery Rd are inside."""
    assert _kinds(_run(tmp_path, *_typec("CYPD3177-24LQXQ", rd=None))) == []
    p = _run(tmp_path, *_typec("CYPD3177-24LQXQ"))
    assert _kinds(p) == ["usb_cc_rd_value"] * 2


OSD = ("OSD6254-1G-IPM", ("V12", "USB0_DP_V12"), ("U12", "USB0_DM_U12"))


def test_am62x_and_osd62x_pm_connect_usb_directly(tmp_path):
    """TI SPRADO3B 7.4.2.1 and Octavo's checklist 62_USB_7: USBn_DP/DM go
    to the connector with nothing in series and no pull-up."""
    for soc in ("OSD6254-1G-IPM", "OSD6254-1G-IPM-ES", "AM6254ATCGGAALW",
                "AM6252ATCGHAALW"):
        p = _run(tmp_path, *_micro(soc, OSD[1], OSD[2]))
        assert _kinds(p) == [], soc
    p = _run(tmp_path, *_micro(*OSD, series={"D+": ("R1", "22R"),
                                             "D-": ("R2", "22R")}))
    assert _kinds(p) == ["usb_series_r_unwanted"] * 2
    assert "SPRADO3B" in p["violations"][0]["msg"]
    p = _run(tmp_path, *_micro(*OSD, pullup=("R3", "1k5")))
    assert _kinds(p) == ["usb_dp_pullup_extra"]
    # AM625SIP has a data sheet of its own; another Octavo SiP isn't the PM
    for other in ("AM625SIP", "OSD32MP157C-512M-BAA"):
        p = _run(tmp_path, *_micro(other, OSD[1], OSD[2]))
        assert _kinds(p) == ["usb_phy_unknown"], other


def _dual_usba(series=None, pullup=None, open2=False):
    """A stacked dual USB-A J1 (D+1/D-1 port 1, D+2/D-2 port 2) on a
    USB2514B's downstream ports 1 and 2. series and pullup: {line: (ref,
    value)}, line one of D+1, D-1, D+2, D-2; a pull-up goes to +3V3. open2:
    port 2's pins left unconnected."""
    series, pullup = series or {}, pullup or {}
    comps = {"J1": "UJ2-ADH-3-TH", "U1": "USB2514B-AEZG"}
    nets = {"+3V3": [("U1", "5", "VDD33_5")],
            "GND": [("J1", "4", "GND1_4"), ("J1", "8", "GND2_8")]}
    hub = {"D+1": ("2", "USBDP_DN1"), "D-1": ("1", "USBDM_DN1"),
           "D+2": ("4", "USBDP_DN2"), "D-2": ("3", "USBDM_DN2")}
    jpins = {"D+1": "3", "D-1": "2", "D+2": "7", "D-2": "6"}
    for line, (upin, uname) in hub.items():
        jp = ("J1", jpins[line], f"{line}_{jpins[line]}")
        if open2 and line.endswith("2"):
            nets[f"unconnected-(J1-{line}-Pad{jpins[line]})"] = [jp]
            continue
        net = f"/USBA{line[-1]}_{'DP' if line[1] == '+' else 'DM'}"
        nets[net] = [jp]
        u = ("U1", upin, f"{uname}_{upin}")
        if line in series:
            ref, val = series[line]
            comps[ref] = val
            nets[net].append((ref, "1", ""))
            nets[net + "_U"] = [(ref, "2", ""), u]
        else:
            nets[net].append(u)
        if line in pullup:
            ref, val = pullup[line]
            comps[ref] = val
            nets[net].append((ref, "1", ""))
            nets["+3V3"].append((ref, "2", ""))
    return comps, nets


def test_hub_ports_on_a_dual_usba_are_read_port_by_port(tmp_path):
    """DS00001692C section 1.0: every resistor is inside the USB251xB. Each
    D+ is judged with its own port's D-, so a fault on port 2's D- shows."""
    p = _run(tmp_path, *_dual_usba())
    assert _kinds(p) == []
    assert p["checked"][0]["connectors"] == ["J1"]
    assert len(p["checked"][0]["phys"]) == 2
    p = _run(tmp_path, *_dual_usba(series={"D-2": ("R1", "22R")}))
    assert _kinds(p) == ["usb_series_r_unwanted"]
    assert p["violations"][0]["refs"] == ["R1", "U1"]
    p = _run(tmp_path, *_dual_usba(pullup={"D-2": ("R4", "1k5")}))
    assert _kinds(p) == ["usb_dm_pullup"]


def test_ch334_hub_needs_nothing_outside_on_either_side(tmp_path):
    """CH334/335 datasheet V3.0: the hub has its own 1.5 k upstream
    pull-up and downstream pull-downs, and WCH's schematics put nothing
    on DPU/DMU or DP1-4/DM1-4 (#1654). CH334P pins: DMU 11, DPU 12, DM1 9,
    DP1 10."""
    up = ("CH334P", ("12", "DPU_12"), ("11", "DMU_11"))
    p = _run(tmp_path, *_micro(*up))
    assert _kinds(p) == []
    p = _run(tmp_path, *_micro(*up, series={"D+": ("R1", "22R"),
                                            "D-": ("R2", "22R")}))
    assert _kinds(p) == ["usb_series_r_unwanted"] * 2
    assert "CH334DS1" in p["violations"][0]["msg"]
    p = _run(tmp_path, *_micro(*up, pullup=("R3", "1k5")))
    assert _kinds(p) == ["usb_dp_pullup_extra"]
    down = ("CH334P", ("10", "DP1_10"), ("9", "DM1_9"))
    assert _kinds(_run(tmp_path, *_micro(*down))) == []
    # CH335F shares the datasheet; CH330 is another part
    assert _kinds(_run(tmp_path, *_micro("CH335F", *up[1:]))) == []
    assert _kinds(_run(tmp_path, *_micro("CH330N", *up[1:]))) == [
        "usb_phy_unknown"]


def test_a_dual_usba_is_not_a_typec_receptacle(tmp_path):
    """D+1 and D+2 are two ports, not one port's two rows of pins."""
    assert _kinds(_run(tmp_path, *_dual_usba(open2=True))) == []


def test_partner_pairs_by_the_phy_pin_name():
    assert check_usb_phy.partner("USBDP_DN2", "USBDM_DN2")
    assert not check_usb_phy.partner("USBDP_DN2", "USBDM_DN1")
    assert check_usb_phy.partner("USB0_DP", "USB0_DM")
    assert check_usb_phy.partner("UD+", "UD-")
    assert not check_usb_phy.partner("PA12", "PA11")


def test_no_netlist_passes(tmp_path):
    pcb = _netlist(tmp_path, {}, {})
    (tmp_path / "s.net").unlink()
    payload, _ = check_usb_phy.run(["--pcb", str(pcb)])
    assert payload["status"] == "pass"


def test_joins_verify_all():
    assert "check_usb_phy" in {c["name"] for c in verify_all.CHECKS}


def test_every_row_names_its_source():
    kb = check_usb_phy.load_kb()
    for row in (kb["phys"] + kb["cc_sinks"] + kb["chokes"]
                + kb["pd_sink_switches"]):
        assert row.get("source"), row["name"]
    for row in kb["chokes"]:
        pads = [p for w in row["windings"] for p in w]
        assert sorted(pads) == ["1", "2", "3", "4"], row["name"]


def test_usb3320_ulpi_phy_is_known(tmp_path):
    """#1033: the USB3320C carries its own terminations (DS00001792F 5.2.2),
    so it is no usb_phy_unknown."""
    p = _run(tmp_path, *_micro("USB3320C-EZK", ("18", "DP_18"),
                               ("19", "DM_19")))
    assert _kinds(p) == []
    p = _run(tmp_path, *_micro("USB3320C-EZK", ("18", "DP_18"),
                               ("19", "DM_19"), pullup=("R3", "1k5")))
    assert "usb_phy_unknown" not in _kinds(p) and _kinds(p)


def _pd_sink(switched=False, en_open=True, loads=("U5",)):
    """#1570: a 30 W amp on a USB-C PD input. U4 STUSB4500 senses VBUS on
    VBUS_VS_DISCH; VBUS_EN_SNK either drives Q1 (a PMOS from VBUS to
    VBUS_SW) or is left open; U5 TPA3116D2 and U6 a buck sit on whichever
    net `switched` picks."""
    comps, nets = _typec()
    del comps["U8"], nets["/USB_DP"], nets["/USB_DM"]
    comps.update({"U4": "STUSB4500QTR", "D1": "SMBJ24A",
                  "U5": "TPA3116D2", "U6": "TPS54331"})
    # VDD on VBUS, VBUS_VS_DISCH behind ST's 1 k discharge resistor
    comps["R40"] = "1k"
    nets["VBUS"] += [("U4", "24", "VDD"), ("R40", "1", ""), ("D1", "1", "K")]
    nets["/PD_VS"] = [("R40", "2", ""), ("U4", "18", "VBUS_VS_DISCH")]
    loadnet = "VBUS"
    if switched:
        comps["Q1"] = "AO3401A"
        comps["R30"] = "100k"
        nets["VBUS"] += [("Q1", "2", "S"), ("R30", "1", "")]
        nets["VBUS_SW"] = [("Q1", "3", "D")]
        loadnet = "VBUS_SW"
    if en_open:
        nets["unconnected-(U4-VBUS_EN_SNK-Pad16)"] = [
            ("U4", "16", "VBUS_EN_SNK")]
    else:
        nets["/EN_SNK"] = [("U4", "16", "VBUS_EN_SNK")]
        if switched:
            nets["/EN_SNK"] += [("Q1", "1", "G"), ("R30", "2", "")]
        else:   # read by an MCU instead
            comps["U9"] = "ESP32-S3-WROOM-1"
            nets["/EN_SNK"].append(("U9", "5", "IO5"))
    for ref, pin in (("U5", "PVCC"), ("U6", "VIN")):
        if ref in loads:
            nets[loadnet].append((ref, "1", pin))
        else:
            del comps[ref]
    return comps, nets


def test_pd_sink_enable_open_with_amp_on_raw_vbus_warns(tmp_path):
    """#1570's measure: U4 VBUS_EN_SNK unconnected, the TPA3116D2 (and a
    buck) straight on VBUS."""
    p = _run(tmp_path, *_pd_sink(loads=("U5", "U6")))
    assert _kinds(p) == ["usb_pd_sink_switch_unused"]
    v = p["violations"][0]
    assert v["pin"] == "VBUS_EN_SNK"
    assert v["refs"] == ["U4", "U5", "U6"]   # the TVS D1 is no load
    assert "TPA3116D2" in v["msg"] and "20 V 1.0 A" in v["bringup"]
    f = p["checked"][0]["pd_switches"][0]
    assert f["enable_open"] and f["raw_vbus_loads"] == ["U5", "U6"]


def test_pd_sink_enable_driving_a_pmos_passes(tmp_path):
    p = _run(tmp_path, *_pd_sink(switched=True, en_open=False))
    assert _kinds(p) == []
    f = p["checked"][0]["pd_switches"][0]
    assert f["raw_vbus_loads"] == [] and f["enable_drives"] == ["Q1", "R30"]


def test_pd_sink_enable_open_with_nothing_on_raw_vbus_passes(tmp_path):
    """The loads already sit behind a switch something else drives."""
    assert _kinds(_run(tmp_path, *_pd_sink(switched=True))) == []


def test_pd_sink_enable_wired_but_loads_on_raw_vbus_passes(tmp_path):
    """VBUS_EN_SNK to an MCU or a POWER_OK-style flag is a design choice
    this rule doesn't judge; only the open pin is the miss."""
    assert _kinds(_run(tmp_path, *_pd_sink(en_open=False))) == []
    # a pin that goes to a net of its own, touching nothing else, is open
    comps, nets = _pd_sink(en_open=False)
    del comps["U9"]
    nets["/EN_SNK"] = [("U4", "16", "VBUS_EN_SNK")]
    assert _kinds(_run(tmp_path, comps, nets)) == \
        ["usb_pd_sink_switch_unused"]


# --- D+/D- swapped at the PHY (#1636) ---------------------------------------

S3 = "ESP32-S3-WROOM-1"


def _swap(payload):
    return [v for v in payload["violations"]
            if v["kind"] == "usb_dp_dm_swapped"]


def test_swapped_pair_fails_and_straight_pair_passes(tmp_path):
    for i, (phy, dp, dm) in enumerate((
            F103,
            ("STM32F405RGT6", ("36", "PB15_36"), ("35", "PB14_35")),
            ("CH340C", ("5", "UD+_5"), ("6", "UD-_6")),
            ("RP2040", ("47", "USB_DP_47"), ("46", "USB_DM_46")),
            ("LPC1768", ("29", "USB_D+_29"), ("30", "USB_D-_30")),
            ("USB3320C-EZK", ("18", "DP_18"), ("19", "DM_19")),
            ("CH334F", ("4", "DPU_4"), ("5", "DMU_5")),
            ("ESP32-C3-MINI-1", ("27", "IO19_27"), ("26", "IO18_26")),
            (S3, ("14", "IO20_14"), ("13", "IO19_13")),
            (S3, ("14", "GPIO20/USB_D+_14"), ("13", "GPIO19/USB_D-_13")))):
        d = tmp_path / str(i)
        d.mkdir()
        assert _swap(_run(d, *_micro(phy, dp, dm))) == [], phy
        hits = _swap(_run(d, *_micro(phy, dm, dp)))
        assert len(hits) == 1, phy        # one finding for the pair, not two
        assert hits[0]["severity"] == "error"
        assert sorted(hits[0]["refs"]) == ["J1", "U1"]
        assert hits[0]["pins"] == [dm[0], dp[0]]


def test_swap_is_seen_through_series_resistors_and_a_choke(tmp_path):
    p = _run(tmp_path, *_micro("RP2040", ("46", "USB_DM_46"),
                               ("47", "USB_DP_47"),
                               series={"D+": ("R1", "27R"),
                                       "D-": ("R2", "27R")}))
    assert _kinds(p) == ["usb_dp_dm_swapped"]
    p = _run(tmp_path, *_choked(F103[0], F103[2], F103[1]))
    assert len(_swap(p)) == 1
    # a turned choke is a short, named as that and not as a swap too
    p = _run(tmp_path, *_choked(F103[0], F103[1], F103[2],
                                pins=("1", "4", "2", "3")))
    assert _swap(p) == []


def test_swap_on_a_hub_that_can_swap_back_is_a_warning(tmp_path):
    up = ("31", "USBDP_UP_31"), ("30", "USBDM_UP_30")
    assert _swap(_run(tmp_path, *_micro("USB2514B-AEZC", *up))) == []
    hit, = _swap(_run(tmp_path, *_micro("USB2514B-AEZC", *up[::-1])))
    assert hit["severity"] == "warning"
    assert "FAh" in hit["msg"]


def test_swap_needs_a_pin_that_says_which_line_it_is(tmp_path):
    """An unknown part, an ESD array and a pin with no D+/D- mark say
    nothing about the pair."""
    for phy, dp, dm in (("XYZ123", ("1", "D-_1"), ("3", "D+_3")),
                        ("USBLC6-2SC6", ("1", "D-_1"), ("3", "D+_3")),
                        ("CH340C", ("5", "TXD_5"), ("6", "RXD_6"))):
        assert _swap(_run(tmp_path, *_micro(phy, dp, dm))) == []


def test_pin_line_reads_names_part_by_part():
    kb = check_usb_phy.load_kb()
    hub = check_usb_phy.row_for(kb["phys"], "USB2514B")
    assert check_usb_phy.pin_line(hub, "USBDM_DN1/PRT_DIS_M1") == "D-"
    assert check_usb_phy.pin_line(hub, "USBDP_DN4/PRT_DIS_P4") == "D+"
    assert check_usb_phy.pin_line(hub, "D+/D-") is None
    assert check_usb_phy.pin_line(hub, "VDD33") is None
