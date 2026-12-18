"""check_reset_drive (issue #339): what an MCU's pins drive before firmware
runs, on synthetic netlists (docs/ingest/test-fw-mech.md's board cases)."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
sys.path.insert(0, str(REPO / "tests"))
import check_reset_drive  # noqa: E402
import verify_all  # noqa: E402
from test_antenna_straps import _by_kind, _netlist  # noqa: E402


def _s3(tmp_path, comps: dict, nets: dict, mcu="ESP32-S3-WROOM-1-N8"):
    c = {"U1": mcu, **comps}
    n = {"+3V3": [("U1", "2", "3V3_2")], "GND": [("U1", "1", "GND_1")]}
    for name, nodes in nets.items():
        n.setdefault(name, []).extend(nodes)
    pcb = _netlist(tmp_path, c, n)
    payload, _ = check_reset_drive.run(["--pcb", str(pcb), "--netlist",
                                        str(tmp_path / "s.net")])
    return _by_kind(payload), payload


def _heater(pin="5", io="IO5", pulldown=None):
    comps = {"R1": "100R", "Q1": "2N7002"}
    nets = {"/HEAT_IO": [("U1", pin, f"{io}_{pin}"), ("R1", "1", "")],
            "/HEAT_G": [("R1", "2", ""), ("Q1", "1", "G")],
            "GND": [("Q1", "2", "S")], "/HEAT_LS": [("Q1", "3", "D")]}
    if pulldown:
        comps["R2"] = pulldown
        nets["/HEAT_G"].append(("R2", "1", ""))
        nets["GND"].append(("R2", "2", ""))
    return comps, nets


def test_floating_low_side_gate_fails(tmp_path):
    """The board case: GPIO5 to a low-side N-FET heater gate through 100 R
    with no pull-down."""
    k, _ = _s3(tmp_path, *_heater())
    (v,) = k["gate_floating"]
    assert v["severity"] == "error" and v["refs"] == ["Q1", "U1"]
    assert v["net"] == "/HEAT_G" and "ground" in v["msg"]
    # GPIO5 glitches low, which leaves an N-FET off
    assert "drive_glitch" not in k


def test_gate_pull_down_passes(tmp_path):
    k, payload = _s3(tmp_path, *_heater(pulldown="10k"))
    assert payload["status"] == "pass", payload["violations"]
    (load,) = payload["checked"][0]["loads"]
    assert load["kind"] == "gate" and "low" in load["por"]


def test_gate_divider_past_vth_fails(tmp_path):
    """A 10 k pull-up against a 10 k pull-down: 1.65 V, past the 2N7002's
    1.0 V VGS(th) min."""
    comps, nets = _heater(pulldown="10k")
    comps["R3"] = "10k"
    nets["/HEAT_G"].append(("R3", "1", ""))
    nets["+3V3"] = [("R3", "2", "")]
    k, _ = _s3(tmp_path, comps, nets)
    (v,) = k["gate_on_at_reset"]
    assert v["severity"] == "error" and abs(v["volts"] - 1.65) < 0.01


def test_usb_dplus_on_a_load_switch_enable_fails(tmp_path):
    """The second board case: a pull-down on the enable, but on GPIO20
    (USB_D+, held high for up to ~170 ms): the glitch is named."""
    comps = {"U2": "TPS22918", "R2": "100k"}
    nets = {"/LOAD_EN": [("U1", "20", "IO20_20"), ("U2", "3", "ON_3"),
                         ("R2", "1", "")],
            "GND": [("R2", "2", "")]}
    k, _ = _s3(tmp_path, comps, nets)
    (v,) = k["drive_glitch"]
    assert v["severity"] == "error" and v["pin"] == "IO20"
    assert "USB_D+" in v["msg"] and v["part_pin"] == "ON"
    assert "enable_floating" not in k


def test_low_glitch_on_a_p_fet_gate_fails(tmp_path):
    """GPIO1-17 glitch low for 60 us: a P-FET high-side switch whose gate
    is pulled up to its source sees it as on."""
    comps = {"Q1": "AO3401", "R2": "10k"}
    nets = {"/HS_G": [("U1", "7", "IO7_7"), ("Q1", "1", "G"),
                      ("R2", "1", "")],
            "+3V3": [("Q1", "2", "S"), ("R2", "2", "")],
            "/HS_OUT": [("Q1", "3", "D")]}
    k, payload = _s3(tmp_path, comps, nets)
    (v,) = k["drive_glitch"]
    assert v["glitch"] == "low" and v["severity"] == "error"
    assert set(k) == {"drive_glitch"}  # its pull-up holds it off otherwise


def test_floating_enable_warns_and_undefined_fails(tmp_path):
    k, _ = _s3(tmp_path, {"U2": "TPS22918"},
               {"/LOAD_EN": [("U1", "5", "IO5_5"), ("U2", "3", "EN_3")]})
    (v,) = k["enable_floating"]
    assert v["severity"] == "warning" and "ground" in v["msg"]
    tmp2 = tmp_path / "b"
    tmp2.mkdir()
    k, _ = _s3(tmp2, {"U2": "TPS22918", "R2": "10k", "R3": "10k"},
               {"/LOAD_EN": [("U1", "5", "IO5_5"), ("U2", "3", "EN_3"),
                             ("R2", "1", ""), ("R3", "1", "")],
                "GND": [("R2", "2", "")], "+3V3": [("R3", "2", "")]})
    (v,) = k["enable_undefined"]
    assert v["severity"] == "error"


def test_active_low_shutdown_pulled_down_passes(tmp_path):
    """lite-main's shape: a TPA3118's SDZ pulled down through 100 k, from
    GPIO21 through 10 k."""
    comps = {"U2": "TPA3118D2", "R1": "10k", "R2": "100k"}
    nets = {"/SDZ_IO": [("U1", "21", "IO21_21"), ("R1", "1", ""),
                        ("R2", "1", "")],
            "/SDZ": [("R1", "2", ""), ("U2", "2", "SDZ")],
            "GND": [("R2", "2", "")]}
    k, payload = _s3(tmp_path, comps, nets, mcu="ESP32-WROVER-E-N8R8")
    assert payload["status"] == "pass", payload["violations"]
    (load,) = payload["checked"][0]["loads"]
    assert load["part_pin"] == "SDZ"


def test_boot_log_pin_drives_an_enable(tmp_path):
    """U0TXD toggles with the ROM boot log: a pulled-down enable on it
    still switches."""
    comps = {"U2": "TPS22918", "R2": "100k"}
    nets = {"/TX_EN": [("U1", "35", "U0TXD_35"), ("U2", "3", "EN_3"),
                       ("R2", "1", "")], "GND": [("R2", "2", "")]}
    k, _ = _s3(tmp_path, comps, nets, mcu="ESP32-WROVER-E-N8R8")
    (v,) = k["drive_glitch"]
    assert v["pin"] == "IO1" and v["glitch"] == "toggle"


def test_c3_nanosecond_glitch_only_warns(tmp_path):
    comps, nets = _heater(pin="7", io="GPIO7", pulldown="10k")
    k, _ = _s3(tmp_path, comps, nets, mcu="ESP32-C3-WROOM-02-N4")
    (v,) = k["drive_glitch"]
    assert v["severity"] == "warning" and v["glitch_us"] < 1


def test_chip_pulled_pin_is_left_to_check_straps(tmp_path):
    """C3 GPIO6's reset pull-up on a bare gate is check_straps'
    load_on_at_reset; this check doesn't repeat it as floating or on."""
    comps, nets = _heater(pin="6", io="GPIO6")
    k, _ = _s3(tmp_path, comps, nets, mcu="ESP32-C3-WROOM-02-N4")
    assert not ({"gate_floating", "gate_on_at_reset"} & set(k))


def test_bjt_base_floating_warns(tmp_path):
    comps = {"R1": "1k", "Q1": "MMBT3904"}
    nets = {"/LED_IO": [("U1", "5", "IO5_5"), ("R1", "1", "")],
            "/LED_B": [("R1", "2", ""), ("Q1", "1", "B")],
            "GND": [("Q1", "2", "E")], "/LED_K": [("Q1", "3", "C")]}
    k, _ = _s3(tmp_path, comps, nets)
    (v,) = k["gate_floating"]
    assert v["severity"] == "warning" and "base" in v["msg"]


def test_fet_on_an_unnamed_rail_is_skipped(tmp_path):
    comps = {"Q1": "AO3401"}
    nets = {"/G": [("U1", "5", "IO5_5"), ("Q1", "1", "G")],
            "/PVDD": [("Q1", "2", "S")], "/OUT": [("Q1", "3", "D")]}
    k, payload = _s3(tmp_path, comps, nets)
    assert payload["status"] == "pass"


# ------------------------------------------- any MCU's GPIO names, any MCU

def test_port_pin_name_is_read():
    """PA5, PB8-BOOT0, AIN0/P0.02, P1_09, GPIO7 and an alias all read as
    GPIOs; a supply or a ball name doesn't."""
    g = check_reset_drive.gpio_name
    assert [g(t) for t in ("PA5", "pb15", "P0.02", "P1_09", "GPIO7",
                           "GP26_ADC0", "IO12")] == \
        ["PA5", "PB15", "P0.02", "P1.09", "IO7", "IO26", "IO12"]
    assert [g(t) for t in ("VDD", "NRST", "BOOT0", "PA", "PZ1", "A3",
                           "OSC_IN", "P10.1", "GPIO1_IO03", "GPIO0_A1",
                           "PIO0_13", "PTA0")] == [None] * 12

    class B:
        pins = {"U1": {"1": {"name": "PB8-BOOT0"}, "2": {"name": "AIN0/P0.02"},
                       "3": {"name": "SWDIO"}, "4": {"name": "VDD"},
                       "5": {"name": "PC14-OSC32_IN"},
                       "6": {"name": "USB_D-"}, "7": {"name": "PA00"}}}
    mcu = {"ref": "U1", "row": {"aliases": {"SWDIO": "PA13",
                                            "USB_D-": "IO19"}}}
    # an alias with a "-" in it is a whole name, looked up before the split;
    # SAM-style PA00 is PA0
    assert check_reset_drive.gpio_pins(B, mcu) == {
        "1": "PB8", "2": "P0.02", "3": "PA13", "5": "PC14", "6": "IO19",
        "7": "PA0"}


def test_s3_usb_dminus_pin_name_still_reads(tmp_path):
    """An S3 symbol pin named USB_D- (the row's alias for IO19) on a bare
    gate: the glitch and the floating gate are both found, as before the
    "-" split."""
    comps, nets = _heater(pin="13", io="USB_D-")
    k, payload = _s3(tmp_path, comps, nets)
    assert k["gate_floating"][0]["pin"] == "IO19"
    assert k["drive_glitch"][0]["pin"] == "IO19"
    assert "not_judged" not in payload


def test_stm32f1_port_pin_gate_floating_fails(tmp_path):
    """The STM32F1 row was found but never read (its pins are PA0, not
    IOn): a bare low-side gate on PA5 now fails as on an ESP32."""
    comps, nets = _heater(pin="15", io="PA5")
    nets["/HEAT_IO"][0] = ("U1", "15", "PA5")
    k, payload = _s3(tmp_path, comps, nets, mcu="STM32F103C8T6")
    (v,) = k["gate_floating"]
    assert v["severity"] == "error" and v["pin"] == "PA5"
    assert "no_row" not in v
    assert "not_judged" not in payload


def test_stm32f1_debug_pin_pull_is_left_to_check_straps(tmp_path):
    """PA13 (SWDIO) has a reset pull-up in the row: check_straps'."""
    comps, nets = _heater(pin="34", io="PA13")
    nets["/HEAT_IO"][0] = ("U1", "34", "PA13")
    k, _ = _s3(tmp_path, comps, nets, mcu="STM32F103C8T6")
    assert not ({"gate_floating", "gate_on_at_reset"} & set(k))


def test_rowless_mcu_is_judged_and_floating_gate_warns(tmp_path):
    """A G4 motor drive with no reset_states.yaml row was nothing_to_judge;
    its bare gate on PA5 is now a warning (the chip's own reset pull isn't
    known without a row) marked no_row."""
    comps, nets = _heater(pin="15", io="PA5")
    nets["/HEAT_IO"][0] = ("U1", "15", "PA5")
    k, payload = _s3(tmp_path, comps, nets, mcu="STM32G431CBT6")
    (v,) = k["gate_floating"]
    assert v["severity"] == "warning" and v["no_row"] is True
    assert "not matched to a reset_states.yaml row" in v["msg"]
    assert "nothing_to_judge" not in payload
    assert payload["checked"][0]["mcus_judged_no_row"] == ["U1"]


def test_rowless_mcu_divider_past_vth_still_fails(tmp_path):
    """The board's own 10 k / 10 k divider holds the gate at 1.65 V: an
    error with a row or without."""
    comps, nets = _heater(pin="15", io="PA5", pulldown="10k")
    nets["/HEAT_IO"][0] = ("U1", "15", "PA5")
    comps["R3"] = "10k"
    nets["/HEAT_G"].append(("R3", "1", ""))
    nets["+3V3"] = [("R3", "2", "")]
    k, _ = _s3(tmp_path, comps, nets, mcu="STM32G431CBT6")
    (v,) = k["gate_on_at_reset"]
    assert v["severity"] == "error" and abs(v["volts"] - 1.65) < 0.01
    assert v["no_row"] is True


def test_rowless_nrf_enable_floating_warns(tmp_path):
    """An nRF-style P0.11 on a load-switch ON pin with no pull."""
    k, payload = _s3(tmp_path, {"U2": "TPS22918"},
                     {"/SENS_EN": [("U1", "7", "P0.11"), ("U2", "3", "ON_3")]},
                     mcu="NRF52833-QDAA")
    (v,) = k["enable_floating"]
    assert v["pin"] == "P0.11" and v["severity"] == "warning"
    assert v["no_row"] is True


def test_rowless_pulled_down_gate_passes(tmp_path):
    comps, nets = _heater(pin="15", io="PA5", pulldown="10k")
    nets["/HEAT_IO"][0] = ("U1", "15", "PA5")
    k, payload = _s3(tmp_path, comps, nets, mcu="STM32G431CBT6")
    assert payload["status"] == "pass", payload["violations"]
    assert "nothing_to_judge" not in payload


def test_rowless_hard_pull_up_warns(tmp_path):
    """A 10 k pull-up alone holds the gate hard on: a load meant to start
    on, a warning with a row or without."""
    comps, nets = _heater(pin="15", io="PA5")
    nets["/HEAT_IO"][0] = ("U1", "15", "PA5")
    comps["R3"] = "10k"
    nets["/HEAT_G"].append(("R3", "1", ""))
    nets["+3V3"] = [("R3", "2", "")]
    k, _ = _s3(tmp_path, comps, nets, mcu="STM32G431CBT6")
    (v,) = k["gate_on_at_reset"]
    assert v["severity"] == "warning" and v["no_row"] is True


def test_rowless_soc_ball_names_go_to_not_judged(tmp_path):
    """An i.MX-style SoC with bank-and-bit ball names: no GPIO name is
    read, so it lands in not_judged and the board is nothing_to_judge."""
    comps, nets = _heater(pin="A1", io="GPIO1_IO03")
    k, payload = _s3(tmp_path, comps, nets, mcu="MIMX8MM6DVTLZAA")
    assert not k
    (left,) = payload["checked"][0]["not_judged"]
    assert left.startswith("U1 (MIMX8MM6DVTLZAA): no pin with a GPIO name")
    assert payload["checked"][0]["mcus_judged_no_row"] == []
    assert payload["checked"][0].get("nothing_to_judge")


def test_known_and_rowless_mcu_on_one_board(tmp_path):
    """An S3 with a row and a row-less G4 beside it: both are judged, only
    the G4 is listed as judged with no row, and only its finding is
    marked no_row."""
    comps, nets = _heater()
    comps["U3"] = "STM32G431CBT6"
    comps.update({"R4": "100R", "Q2": "2N7002"})
    nets.update({"/FAN_IO": [("U3", "15", "PA5"), ("R4", "1", "")],
                 "/FAN_G": [("R4", "2", ""), ("Q2", "1", "G")],
                 "/FAN_LS": [("Q2", "3", "D")]})
    nets["GND"].append(("Q2", "2", "S"))
    k, payload = _s3(tmp_path, comps, nets)
    by_pin = {v["pin"]: v for v in k["gate_floating"]}
    assert by_pin["IO5"]["severity"] == "error" and "no_row" not in by_pin["IO5"]
    assert by_pin["PA5"]["severity"] == "warning" and by_pin["PA5"]["no_row"]
    assert payload["checked"][0]["mcus_judged_no_row"] == ["U3"]


def test_joins_verify_all():
    assert "check_reset_drive" in {c["name"] for c in verify_all.CHECKS}


# enable_driver_unpowered (#1597): netlists in check_backfeed's form, nodes
# as (ref, pin, pinfunction, pintype)

def _write(tmp_path, comps, nets) -> Path:
    c = " ".join(f'(comp (ref "{r}") (value "{v}"))' for r, v in comps.items())
    n = []
    for i, (name, nodes) in enumerate(nets.items()):
        nd = " ".join(f'(node (ref "{r}") (pin "{p}") (pinfunction "{f}") '
                      f'(pintype "{t}"))' for r, p, f, t in nodes)
        n.append(f'(net (code "{i + 1}") (name "{name}") {nd})')
    (tmp_path / "b.net").write_text(
        f'(export (version "E") (components {c}) (nets {" ".join(n)}))',
        encoding="utf-8")
    pcb = tmp_path / "b.kicad_pcb"
    pcb.write_text("""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup))
""", encoding="utf-8")
    return pcb


def _add(nets, name, *nodes):
    nets.setdefault(name, []).extend(nodes)


def _self_hold(driver="U3"):
    """J1 USB -> U1 LDO -> +3V3, which powers DRIVER; DRIVER holds U1's EN.
    With U1 off its driver is off too, so only a pull keeps EN defined."""
    comps = {"J1": "USB_C", "U1": "AP2112K-3.3", "U3": "STM32G031K8",
             "U4": "74LVC1G08"}
    nets = {}
    _add(nets, "/VBUS", ("J1", "1", "VBUS", "passive"),
         ("U1", "1", "VIN", "power_in"))
    _add(nets, "GND", ("J1", "2", "GND", "passive"),
         ("U1", "2", "GND", "power_in"), ("U3", "2", "VSS", "power_in"),
         ("U4", "3", "GND", "power_in"))
    _add(nets, "/+3V3", ("U1", "5", "VOUT", "power_out"),
         ("U3", "1", "VDD", "power_in"), ("U4", "5", "VCC", "power_in"))
    drv = {"U3": ("U3", "10", "PA5", "bidirectional"),
           "U4": ("U4", "4", "Y", "output")}[driver]
    _add(nets, "/LDO_EN", drv, ("U1", "3", "EN", "input"))
    return comps, nets


def _run_en(tmp_path, comps, nets):
    pcb = _write(tmp_path, comps, nets)
    payload, _ = check_reset_drive.run(["--pcb", str(pcb), "--netlist",
                                        str(tmp_path / "b.net")])
    return _by_kind(payload), payload


def _pull(comps, nets, r="R1", ohm="100k", to="GND", net="/LDO_EN",
          dnp=False):
    comps[r] = f"{ohm} DNP" if dnp else ohm
    _add(nets, net, (r, "1", "", "passive"))
    _add(nets, to, (r, "2", "", "passive"))


def test_enable_with_unpowered_driver_and_no_pull_fails(tmp_path):
    """A logic gate on U1's own output drives U1's EN, no pull: with U1
    off the gate is off and EN floats."""
    k, payload = _run_en(tmp_path, *_self_hold("U4"))
    (v,) = k["enable_driver_unpowered"]
    assert v["severity"] == "error" and v["why"] == "floating"
    assert v["part"] == "U1" and v["refs"] == ["U1", "U4"]
    assert v["off_level"] == "low"
    (f,) = payload["checked"][0]["enables"]
    assert f["part"] == "U1" and f["volts"] is None


def test_mcu_driven_self_hold_replaces_the_floating_warning(tmp_path):
    k, _ = _run_en(tmp_path, *_self_hold("U3"))
    (v,) = k["enable_driver_unpowered"]
    assert v["refs"] == ["U1", "U3"]
    assert not [w for w in k.get("enable_floating", [])
                if w.get("part_pin") == "EN" and "U1" in w["refs"]]


def test_enable_with_firm_pulldown_passes(tmp_path):
    comps, nets = _self_hold("U4")
    _pull(comps, nets)
    k, payload = _run_en(tmp_path, comps, nets)
    assert "enable_driver_unpowered" not in k
    (f,) = payload["checked"][0]["enables"]
    assert f["volts"] == 0


def test_weak_pulldown_fails_on_bias_current(tmp_path):
    """1 uA through 1 Mohm lifts EN 1 V, past VIL 0.4 V."""
    comps, nets = _self_hold("U4")
    _pull(comps, nets, ohm="1M")
    k, _ = _run_en(tmp_path, comps, nets)
    (v,) = k["enable_driver_unpowered"]
    assert v["why"] == "bias" and "R1" not in v["refs"]


def test_pull_to_the_on_level_is_a_fact_not_a_finding(tmp_path):
    comps, nets = _self_hold("U4")
    _pull(comps, nets, to="/VBUS")
    k, payload = _run_en(tmp_path, comps, nets)
    assert "enable_driver_unpowered" not in k
    (f,) = payload["checked"][0]["enables"]
    assert f["volts"] == 5.0


def test_dnp_pulldown_counts_as_absent(tmp_path):
    comps, nets = _self_hold("U4")
    _pull(comps, nets, dnp=True)
    k, _ = _run_en(tmp_path, comps, nets)
    assert k["enable_driver_unpowered"][0]["why"] == "floating"


def test_zero_ohm_link_and_series_resistor_are_followed(tmp_path):
    """U2, a second LDO off VBUS, has its EN reached from U4 (on +3V3)
    through R2 0R and R3 1k, the pulldown on the driver's side of R3: the
    link and one series resistor are read through."""
    comps, nets = _self_hold("U4")
    comps.update({"U2": "AP2112K-3.3", "R2": "0R", "R3": "1k"})
    _add(nets, "/VBUS", ("U2", "1", "VIN", "power_in"))
    _add(nets, "GND", ("U2", "2", "GND", "power_in"))
    _add(nets, "/+3V3_SENS", ("U2", "5", "VOUT", "power_out"))
    _add(nets, "/G_Y", ("U4", "6", "Y2", "output"), ("R2", "1", "", "passive"))
    _add(nets, "/G_Y2", ("R2", "2", "", "passive"), ("R3", "1", "", "passive"))
    _add(nets, "/SENS_EN", ("R3", "2", "", "passive"),
         ("U2", "3", "EN", "input"))
    k, _ = _run_en(tmp_path, comps, nets)
    (v,) = [v for v in k["enable_driver_unpowered"] if v["part"] == "U2"]
    assert v["refs"] == ["U2", "U4"] and v["why"] == "floating"
    _pull(comps, nets, net="/G_Y2")
    k, _ = _run_en(tmp_path, comps, nets)
    assert not [v for v in k.get("enable_driver_unpowered", [])
                if v["part"] == "U2"]


def test_driver_live_whenever_the_part_is_passes(tmp_path):
    """U2, a second LDO off VBUS, enabled by the MCU on +3V3 from U1, whose
    EN is tied to VBUS: the MCU is powered whenever U2 is."""
    comps, nets = _self_hold("U3")
    del nets["/LDO_EN"]
    nets["/VBUS"].append(("U1", "3", "EN", "input"))
    comps["U2"] = "AP2112K-3.3"
    _add(nets, "/VBUS", ("U2", "1", "VIN", "power_in"))
    _add(nets, "GND", ("U2", "2", "GND", "power_in"))
    _add(nets, "/+3V3_SENS", ("U2", "5", "VOUT", "power_out"))
    _add(nets, "/SENS_EN", ("U3", "10", "PA5", "bidirectional"),
         ("U2", "3", "EN", "input"))
    k, payload = _run_en(tmp_path, comps, nets)
    assert "enable_driver_unpowered" not in k
    seen = payload["checked"][0]
    assert not seen["enables"]
    assert not [x for x in seen.get("not_judged", []) if "U2 EN" in x]


def _active_low(func, pull=None):
    """U1's enable pin named FUNC, driven by U4 on U1's own output."""
    comps, nets = _self_hold("U4")
    nets["/LDO_EN"] = [("U4", "4", "Y", "output"), ("U1", "3", func, "input")]
    if pull:
        _pull(comps, nets, ohm=pull[0], to=pull[1])
    return comps, nets


def test_barred_enable_is_off_high(tmp_path):
    """~{EN} is on low: floating fails with the off level high, and a weak
    pull-up to VBUS fails on bias where a firm one passes."""
    k, _ = _run_en(tmp_path, *_active_low("~{EN}"))
    (v,) = k["enable_driver_unpowered"]
    assert v["why"] == "floating" and v["off_level"] == "high"
    assert "own supply" in v["msg"]
    k, _ = _run_en(tmp_path, *_active_low("~{EN}", ("5M", "/VBUS")))
    assert k["enable_driver_unpowered"][0]["why"] == "bias"
    k, _ = _run_en(tmp_path, *_active_low("~{EN}", ("100k", "/VBUS")))
    assert "enable_driver_unpowered" not in k


def test_shdn_is_read_as_check_straps_reads_it(tmp_path):
    """SHDN is on high (check_straps' part_on): a 1M pull-down is weak,
    10k passes, and a pull-up holds it on, a fact."""
    k, _ = _run_en(tmp_path, *_active_low("SHDN", ("1M", "GND")))
    (v,) = k["enable_driver_unpowered"]
    assert v["why"] == "bias" and v["off_level"] == "low"
    k, _ = _run_en(tmp_path, *_active_low("SHDN", ("10k", "GND")))
    assert "enable_driver_unpowered" not in k
    k, payload = _run_en(tmp_path, *_active_low("SHDN", ("100k", "/VBUS")))
    assert "enable_driver_unpowered" not in k
    assert payload["checked"][0]["enables"][0]["volts"] == 5.0


def test_every_power_state_is_judged(tmp_path):
    """U2's EN, driven by U4 on J2's rail, has 1M to J3's +5V_B and 270k to
    ground: 0 V with J3 off, 1.06 V (undefined) with it on."""
    comps = {"J1": "USB_C", "J2": "CONN_01x02", "J3": "CONN_01x02",
             "U2": "AP2112K-3.3", "U4": "74LVC1G08", "R1": "1M",
             "R2": "270k"}
    nets = {}
    _add(nets, "/VBUS", ("J1", "1", "VBUS", "passive"),
         ("U2", "1", "VIN", "power_in"))
    _add(nets, "/+5V_A", ("J2", "1", "", "passive"),
         ("U4", "5", "VCC", "power_in"))
    _add(nets, "/+5V_B", ("J3", "1", "", "passive"),
         ("R1", "2", "", "passive"))
    _add(nets, "GND", ("J1", "2", "GND", "passive"),
         ("J2", "2", "", "passive"), ("J3", "2", "", "passive"),
         ("U2", "2", "GND", "power_in"), ("U4", "3", "GND", "power_in"),
         ("R2", "2", "", "passive"))
    _add(nets, "/+3V3", ("U2", "5", "VOUT", "power_out"))
    _add(nets, "/EN2", ("U4", "4", "Y", "output"), ("U2", "3", "EN", "input"),
         ("R1", "1", "", "passive"), ("R2", "1", "", "passive"))
    k, _ = _run_en(tmp_path, comps, nets)
    (v,) = k["enable_driver_unpowered"]
    assert v["why"] == "undefined" and 1.0 < v["volts"] < 1.1


def test_solder_jumper_link_is_read_through(tmp_path):
    """U2, a second LDO off VBUS, has its EN reached from U4 (on +3V3)
    through JP1, a bridged solder jumper: the link joins the node."""
    comps, nets = _self_hold("U4")
    comps.update({"U2": "AP2112K-3.3", "JP1": "SolderJumper_2_Bridged"})
    _add(nets, "/VBUS", ("U2", "1", "VIN", "power_in"))
    _add(nets, "GND", ("U2", "2", "GND", "power_in"))
    _add(nets, "/+3V3_SENS", ("U2", "5", "VOUT", "power_out"))
    _add(nets, "/G_Y", ("U4", "6", "Y2", "output"),
         ("JP1", "1", "A", "passive"))
    _add(nets, "/SENS_EN", ("JP1", "2", "B", "passive"),
         ("U2", "3", "EN", "input"))
    k, _ = _run_en(tmp_path, comps, nets)
    (v,) = [v for v in k["enable_driver_unpowered"] if v["part"] == "U2"]
    assert v["refs"] == ["U2", "U4"] and v["why"] == "floating"


def test_dedupe_keeps_another_parts_floating_warning(tmp_path):
    """U3's PA5 holds U1's EN (the new error) and PA6 drives U5's EN, a
    load switch on U3's own rail, with no pull: U5's enable_floating
    warning is another load's and stays."""
    comps, nets = _self_hold("U3")
    comps["U5"] = "TPS22918"
    _add(nets, "/+3V3", ("U5", "1", "VIN", "power_in"))
    _add(nets, "GND", ("U5", "2", "GND", "power_in"))
    _add(nets, "/SW_EN", ("U3", "11", "PA6", "bidirectional"),
         ("U5", "3", "EN", "input"))
    _add(nets, "/SW_OUT", ("U5", "4", "VOUT", "power_out"))
    k, _ = _run_en(tmp_path, comps, nets)
    assert [v["part"] for v in k["enable_driver_unpowered"]] == ["U1"]
    (w,) = k["enable_floating"]
    assert w["load"] == "U5" and w["refs"] == ["U3", "U5"]
