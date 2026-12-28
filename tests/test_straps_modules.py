"""check_straps on modules (taxonomy class 13): ESP8266 / ESP-WROOM-02 and
the ESP-01/07/12 modules, the ESP32-S2, the Raspberry Pi Pico and the
nRF52840 (MDBT50Q), each with a planted fault and its quiet twin. Rows:
reference/reset_states.yaml, each cited to the maker's datasheet."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "lib"))
import check_straps  # noqa: E402


def _board(tmp_path, comps: dict, nets: dict) -> dict:
    """comps {ref: value, or (value, lib_id, footprint)}; nets {name:
    [(ref, pin, pinfunction)]}: the check's JSON for that netlist on an
    empty board."""
    def comp(r, v):
        v, lib, fp = (v, "", "") if isinstance(v, str) else v
        lib, part = lib.split(":") if lib else ("", "")
        return (f'(comp (ref "{r}") (value "{v}")'
                + (f' (footprint "{fp}")' if fp else "")
                + (f' (libsource (lib "{lib}") (part "{part}"))' if part
                   else "") + ")")
    c = " ".join(comp(r, v) for r, v in comps.items())
    n = []
    for i, (name, nodes) in enumerate(nets.items()):
        nd = " ".join(f'(node (ref "{r}") (pin "{p}") (pinfunction "{f}") '
                      f'(pintype "passive"))' for r, p, f in nodes)
        n.append(f'(net (code "{i + 1}") (name "{name}") {nd})')
    (tmp_path / "s.net").write_text(
        f'(export (version "E") (components {c}) (nets {" ".join(n)}))',
        encoding="utf-8")
    pcb = tmp_path / "s.kicad_pcb"
    pcb.write_text("""(kicad_pcb (version 20260206) (generator "test")
  (general (thickness 1.6))
  (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
  (setup)
  (gr_rect (start 0 0) (end 60 40) (stroke (width 0.1)) (fill no)
    (layer "Edge.Cuts")))
""", encoding="utf-8")
    payload, _ = check_straps.run(["--pcb", str(pcb), "--netlist",
                                   str(tmp_path / "s.net")])
    return payload


def _kinds(payload) -> dict:
    out = {}
    for v in payload["violations"]:
        out.setdefault(v["kind"], []).append(v)
    return out


def _esp8266(tmp_path, value="ESP-WROOM-02", io15_to="GND", en_to="+3V3",
             io0_to=None, names=("GPIO15", "GPIO0", "GPIO2", "EN")):
    """An ESP8266 part: IO15 through R1 10k to io15_to, EN through R2 10k
    to en_to, IO0 through R3 10k to io0_to, IO2 bare (None = floating)."""
    io15, io0, io2, en = names
    # TP1 and TP2: a way in to the bootloader and to reset (#1633)
    comps = {"U1": value, "R1": "10k", "R2": "10k", "R3": "10k",
             "TP1": "EN", "TP2": "IO0"}
    nets = {"+3V3": [("U1", "1", "3V3")], "GND": [("U1", "9", "GND")],
            "/IO15": [("U1", "15", io15), ("R1", "1", "")],
            "/EN": [("U1", "3", en), ("R2", "1", ""), ("TP1", "1", "")],
            "/IO0": [("U1", "18", io0), ("R3", "1", ""), ("TP2", "1", "")],
            "/IO2": [("U1", "17", io2)]}
    for ref, rail, net in (("R1", io15_to, "/IO15"), ("R2", en_to, "/EN"),
                           ("R3", io0_to, "/IO0")):
        if rail:
            nets[rail].append((ref, "2", ""))
        else:   # no resistor fitted
            del comps[ref]
            nets[net].remove((ref, "1", ""))
    return _board(tmp_path, comps, nets)


def test_wroom02_strapped_for_flash_boot_passes(tmp_path):
    p = _esp8266(tmp_path)
    assert p["violations"] == [], p["violations"]
    seen = p["checked"][0]
    assert seen["mcus"] == ["U1"] and seen["mcus_unknown"] == []
    straps = {s["strap"]: s for s in seen["straps"]}
    assert set(straps) == {"IO15", "IO0", "IO2", "EN"}
    assert "low" in straps["IO15"]["por"] and "high" in straps["IO2"]["por"]


def test_planted_wroom02_gpio15_pulled_up_fails(tmp_path):
    """MTDO high at power-on boots the SDIO mode, not the flash."""
    (v,) = _kinds(_esp8266(tmp_path, io15_to="+3V3"))["strap_level"]
    assert v["strap"] == "IO15" and v["severity"] == "error"
    assert "SDIO" in v["msg"]
    # the resistor that sets the level is named apart from the refs, which
    # stay the controller's (the sweep keys a finding on its refs)
    assert v["pull_refs"] == ["R1"] and v["refs"] == ["U1"]


def test_planted_wroom02_gpio0_pulled_down_fails(tmp_path):
    (v,) = _kinds(_esp8266(tmp_path, io0_to="GND"))["strap_level"]
    assert v["strap"] == "IO0"


def test_bare_esp8266ex_floating_gpio15_and_en_fail(tmp_path):
    """The bare chip and the WROOM-02 have no strap resistors of their
    own: MTDO and CHIP_EN left floating are faults, named as on the chip."""
    p = _esp8266(tmp_path, value="ESP8266EX", io15_to=None, en_to=None,
                 names=("MTDO", "GPIO0", "GPIO2", "CHIP_EN"))
    assert {v["strap"] for v in _kinds(p)["strap_level"]} == {"IO15", "EN"}
    # floating: no resistor sets them
    assert all(v["pull_refs"] == [] for v in _kinds(p)["strap_level"])


def test_esp12f_floating_straps_are_not_judged(tmp_path):
    """An ESP-12F may pull GPIO15 and EN on the module; no datasheet here
    says, so a strap the board leaves floating is not judged."""
    p = _esp8266(tmp_path, value="ESP-12F", io15_to=None, en_to=None)
    assert p["violations"] == [], p["violations"]
    seen = p["checked"][0]
    assert seen["mcus"] == ["U1"] and seen["mcus_unknown"] == []
    left = p["not_judged"]
    assert len(left) == 2 and any("IO15" in x for x in left)
    assert any(x.startswith("U1 EN") for x in left)


def test_planted_esp12f_gpio15_pulled_up_still_fails(tmp_path):
    """A wrong level the board itself sets is judged on any module."""
    (v,) = _kinds(_esp8266(tmp_path, value="ESP-12F",
                           io15_to="+3V3"))["strap_level"]
    assert v["strap"] == "IO15"


def test_esp_psram_is_no_mcu(tmp_path):
    p = _board(tmp_path, {"U2": "ESP-PSRAM64H"},
               {"/CS": [("U2", "1", "CE#")]})
    assert p["violations"] == [] and p["checked"][0]["mcus"] == []


def _s2(tmp_path, io45_to):
    # EN: 10 k and 1 uF, Espressif's RC delay (enable_rc, #1571)
    # SW1: the reset button; IO0 isn't drawn (#1633)
    comps = {"U1": "ESP32-S2-WROOM", "R1": "10k", "R2": "10k", "C1": "1u",
             "SW1": "RESET"}
    nets = {"+3V3": [("U1", "2", "3V3"), ("R2", "2", "")],
            "GND": [("U1", "1", "GND"), ("C1", "2", ""), ("SW1", "2", "")],
            "/EN": [("U1", "45", "EN"), ("R2", "1", ""), ("C1", "1", ""),
                    ("SW1", "1", "")],
            "/IO45": [("U1", "38", "IO45"), ("R1", "1", "")]}
    nets[io45_to].append(("R1", "2", ""))
    return _board(tmp_path, comps, nets)


def test_s2_gpio45_pulled_down_passes(tmp_path):
    p = _s2(tmp_path, "GND")
    assert p["violations"] == [], p["violations"]
    assert p["checked"][0]["mcus_unknown"] == []


def test_planted_s2_gpio45_pulled_up_fails(tmp_path):
    """GPIO45 = 1 sets VDD_SPI to 1.8 V under the module's 3.3 V flash."""
    (v,) = _kinds(_s2(tmp_path, "+3V3"))["strap_level"]
    assert v["strap"] == "IO45" and "1.8 V" in v["msg"]


def _pico(tmp_path, value="RaspberryPi_Pico", gate_rail="GND"):
    """A Pico with GPIO26_ADC0 driving Q1's gate (10k to gate_rail)."""
    comps = {"U1": value, "Q1": "2N7002", "R1": "10k"}
    nets = {"GND": [("U1", "3", "GND")], "+3V3": [("U1", "36", "3V3")],
            "/RUN": [("U1", "30", "RUN")],
            "/GATE": [("U1", "31", "GPIO26_ADC0"), ("Q1", "1", "G"),
                      ("R1", "1", "")],
            "/LOAD": [("Q1", "3", "D")]}
    nets[gate_rail].append(("R1", "2", ""))
    nets["GND"].append(("Q1", "2", "S"))
    return _board(tmp_path, comps, nets)


def test_pico_header_names_map_to_the_rp2040(tmp_path):
    board = type("B", (), {})()
    board.pins = {"U1": {"31": {"name": "GPIO26_ADC0"},
                         "1": {"name": "GP0"}, "30": {"name": "RUN"}}}
    kb = check_straps.load_kb()
    row = next(r for r in kb["mcus"] if r["family"] == "Raspberry Pi Pico")
    pins = check_straps.mcu_pins(board, {"ref": "U1", "row": row})
    assert pins["IO26"] == "31" and pins["IO0"] == "1"
    # the Pico takes the RP2040's pulls by `like`
    assert row["reset_pulls"]["IO26"]["pull"] == "down"


def test_pico_is_judged_not_unknown(tmp_path):
    p = _pico(tmp_path)
    seen = p["checked"][0]
    assert seen["mcus"] == ["U1"] and seen["mcus_unknown"] == []
    assert "mcu_unknown" not in _kinds(p)


def test_pico_2_is_not_taken_for_an_rp2040(tmp_path):
    kb = check_straps.load_kb()
    for val in ("Pico 2", "Pico2", "Pico_2W", "RaspberryPi_Pico2"):
        hits = [r["family"] for r in kb["mcus"] if r["_match"].search(val)]
        assert hits == ["Raspberry Pi Pico 2"], (val, hits)
    for val in ("Pico", "Pico W", "Pico_W", "RaspberryPi_Pico_W",
                "Pico-1 ROM"):
        assert any(r["family"] == "Raspberry Pi Pico"
                   and r["_match"].search(val) for r in kb["mcus"]), val


def test_mdbt50q_is_judged_with_no_straps(tmp_path):
    p = _board(tmp_path, {"U1": "MDBT50Q-1MV2"},
               {"/RST": [("U1", "40", "~{RESET}/P0.18")]})
    assert p["violations"] == [], p["violations"]
    seen = p["checked"][0]
    assert seen["mcus"] == ["U1"] and seen["mcus_unknown"] == []


def _esp_io9(tmp_path, value, io9_to):
    """An ESP32-H2 / C2 with IO9 (BOOT) through R1 10k to io9_to (None:
    bare) and EN pulled up."""
    comps = {"U1": value, "R1": "10k", "R2": "10k"}
    nets = {"+3V3": [("U1", "1", "VDD3P3"), ("R2", "2", "")],
            "GND": [("U1", "2", "GND")],
            "/EN": [("U1", "3", "CHIP_EN"), ("R2", "1", "")],
            "/IO9": [("U1", "9", "GPIO9"), ("R1", "1", "")]}
    if io9_to:
        nets[io9_to].append(("R1", "2", ""))
    else:
        del comps["R1"]
        nets["/IO9"].remove(("R1", "1", ""))
    return _board(tmp_path, comps, nets)


def test_esp32_h2_and_c2_boot_pin_pulled_up_passes(tmp_path):
    for i, value in enumerate(("ESP32-H2-MINI-1", "ESP32-C2", "ESP8684H2")):
        d = tmp_path / str(i)
        d.mkdir()
        for to in ("+3V3", None):
            p = _esp_io9(d, value, to)
            seen = p["checked"][0]
            assert seen["mcus"] == ["U1"] and seen["mcus_unknown"] == [], \
                value
            assert "strap_level" not in _kinds(p), (value, p["violations"])


def test_planted_esp32_h2_and_c2_boot_pin_pulled_down_fails(tmp_path):
    """IO9 low at reset boots the ROM's download mode, not the flash."""
    for i, value in enumerate(("ESP32-H2", "ESP32-C2")):
        d = tmp_path / str(i)
        d.mkdir()
        (v,) = _kinds(_esp_io9(d, value, "GND"))["strap_level"]
        assert v["strap"] == "IO9" and v["severity"] == "error", value


def _rp2350(tmp_path, value="RP2350A", ss_to=None, ce_part=False,
            ce_vcc=None):
    """An RP2350 with QSPI_SS through R1 10k to ss_to (None: bare, the
    chip's own pull-up holds it) and, with ce_part, GPIO9 on U2's ~CE.
    ce_vcc wires U2's VCC: "rail" on +3V3; "socket" on /VHOST, which feeds
    +5V through D1's anode (a host's ROM socket drawn as the EPROM);
    "cathode" on /VMEM, fed from +5V through D1 (an OR-ed memory supply)."""
    # TP1 and TP2: a way in to reset and BOOTSEL (#1633)
    comps = {"U1": value, "R1": "10k", "TP1": "RUN", "TP2": "BOOTSEL"}
    nets = {"+3V3": [("U1", "1", "IOVDD")], "GND": [("U1", "61", "GND")],
            "/RUN": [("U1", "26", "RUN"), ("TP1", "1", "")],
            "/QSPI_SS": [("U1", "60", "QSPI_SS"), ("R1", "1", ""),
                         ("TP2", "1", "")]}
    if ss_to:
        nets[ss_to].append(("R1", "2", ""))
    else:
        del comps["R1"]
        nets["/QSPI_SS"].remove(("R1", "1", ""))
    if ce_part:
        comps["U2"] = "AT28C64"
        nets["/CE"] = [("U1", "13", "GPIO9"), ("U2", "20", "~{CE}")]
    if ce_vcc == "rail":
        nets["+3V3"].append(("U2", "28", "VCC"))
    elif ce_vcc in ("socket", "cathode"):
        comps["D1"] = "1N5819WS"
        far, near = ("A", "K") if ce_vcc == "socket" else ("K", "A")
        pins = {"A": "2", "K": "1"}
        vnet = "/VHOST" if ce_vcc == "socket" else "/VMEM"
        nets[vnet] = [("U2", "28", "VCC"), ("D1", pins[far], far)]
        nets["+5V"] = [("D1", pins[near], near)]
    return _board(tmp_path, comps, nets)


def test_rp2350_qspi_ss_bare_passes(tmp_path):
    p = _rp2350(tmp_path)
    assert p["violations"] == [], p["violations"]
    seen = p["checked"][0]
    assert seen["mcus"] == ["U1"] and seen["mcus_unknown"] == []


def test_planted_rp2350_qspi_ss_pulled_down_fails(tmp_path):
    """QSPI_SS low at reset enters the BOOTSEL USB boot, not the flash."""
    (v,) = _kinds(_rp2350(tmp_path, ss_to="GND"))["strap_level"]
    assert v["strap"] == "QSPI_SS" and v["severity"] == "error"


def test_planted_rp2350_gpio_pull_down_enables_a_part(tmp_path):
    """Every RP2350 GPIO is pulled down from reset: an active-low enable
    on one reads low and the part is on before firmware runs."""
    (v,) = _kinds(_rp2350(tmp_path, ce_part=True))["load_on_at_reset"]
    assert v["pin"] == "IO9"


def test_planted_eprom_on_a_rail_with_ce_pulled_low_fails(tmp_path):
    """A real EPROM powered from a board rail, ~CE on a GPIO the RP2350
    pulls down at reset: it is selected before firmware runs (#1774's
    loud twin)."""
    (v,) = _kinds(_rp2350(tmp_path, ce_part=True,
                          ce_vcc="rail"))["load_on_at_reset"]
    assert v["refs"] == ["U1", "U2"]


def test_planted_eprom_on_an_ored_supply_still_fails(tmp_path):
    """A memory fed through a diode's cathode is still a load here."""
    (v,) = _kinds(_rp2350(tmp_path, ce_part=True,
                          ce_vcc="cathode"))["load_on_at_reset"]
    assert v["refs"] == ["U1", "U2"]


def test_host_rom_socket_drawn_as_an_eprom_passes(tmp_path):
    """#1774: the EPROM symbol stands for the host's ROM socket. Its VCC
    feeds the board through a diode's anode, so the host drives ~CE and
    nothing on the board is switched on by the RP2350's reset pull."""
    p = _rp2350(tmp_path, ce_part=True, ce_vcc="socket")
    assert "load_on_at_reset" not in _kinds(p), p["violations"]


def test_pico_2_is_judged_as_an_rp2350(tmp_path):
    p = _pico(tmp_path, value="RaspberryPi_Pico2")
    seen = p["checked"][0]
    assert seen["mcus"] == ["U1"] and seen["mcus_unknown"] == []
    # GPIO26 pulled down holds Q1 off, as on the Pico
    assert "load_on_at_reset" not in _kinds(p)


# MCUs found past the start of the Value (a type word first, the family
# only in the symbol or footprint name), and parts with no row named as such


def test_planted_module_after_type_word_gpio15_pulled_up_fails(tmp_path):
    """Planted fault: "WiFi module ESP-12F" is the ESP-12F, so its GPIO15
    pulled up is judged (it read as no MCU while only the Value's start
    was matched)."""
    p = _esp8266(tmp_path, value="WiFi module ESP-12F", io15_to="+3V3")
    (v,) = _kinds(p)["strap_level"]
    assert v["strap"] == "IO15" and v["severity"] == "error"
    assert p["checked"][0]["mcus"] == ["U1"]


def test_module_after_type_word_strapped_right_passes(tmp_path):
    """Quiet twin: the same module with GPIO15 pulled down."""
    for value in ("WiFi module ESP-12F", "Module, ESP-12F"):
        d = tmp_path / str(len(value))
        d.mkdir()
        p = _esp8266(d, value=value)
        assert p["violations"] == [], (value, p["violations"])
        seen = p["checked"][0]
        assert seen["mcus"] == ["U1"] and seen["mcus_unknown"] == []


def test_family_letters_inside_a_longer_word_stay_unmatched(tmp_path):
    """Quiet twin: a plain part whose Value holds the letters "ESP-12F"
    inside a longer word is no ESP-12F and no MCU."""
    p = _board(tmp_path, {"U4": "Buffer PRESP-12F", "R1": "10k"},
               {"+3V3": [("U4", "5", "VCC"), ("R1", "2", "")],
                "GND": [("U4", "3", "GND")],
                "/A": [("U4", "2", "A"), ("R1", "1", "")],
                "/Y": [("U4", "4", "Y")]})
    assert p["violations"] == [], p["violations"]
    seen = p["checked"][0]
    assert seen["mcus"] == [] and seen["mcus_unknown"] == []
    assert p["nothing_to_judge"] == "no MCU on the board"


def test_module_found_by_symbol_or_footprint_name(tmp_path):
    """A Value that names no family: the symbol (lib_id) or the footprint
    says ESP-12F, and the part has its strap pins, so the planted GPIO15
    pull-up is judged."""
    for value in (("WiFi", "RF_Module:ESP-12F", ""),
                  ("WiFi", "", "RF_Module:ESP-12E")):
        d = tmp_path / ("lib" if value[1] else "fp")
        d.mkdir()
        p = _esp8266(d, value=value, io15_to="+3V3")
        (v,) = _kinds(p)["strap_level"]
        assert v["strap"] == "IO15", value


def test_family_name_without_its_strap_pins_is_no_row_not_a_guess(tmp_path):
    """A chip named after a family it isn't (a USB-UART "for ESP32-C3")
    has none of that row's strap pins: not judged as that MCU, and the
    coverage line says no row rather than no MCU."""
    p = _board(tmp_path, {"U2": "USB-UART for ESP32-C3"},
               {"+3V3": [("U2", "16", "VCC")], "GND": [("U2", "1", "GND")],
                "/TX": [("U2", "2", "TXD")], "/RX": [("U2", "3", "RXD")]})
    seen = p["checked"][0]
    assert seen["mcus"] == [] and seen["mcus_unknown"] == ["U2"]
    assert "strap_level" not in _kinds(p)
    assert p["nothing_to_judge"].startswith(
        "reference/reset_states.yaml has no row for U2 (")


def test_part_with_boot_pins_and_no_row_is_no_row_not_no_mcu(tmp_path):
    """A U part with an MCU's boot pins (BOOT0; IO0 with EN) and a Value
    no row or mcu_like knows is reported as no row; a regulator's EN and a
    quad-SPI flash's IO0 alone are not boot pins."""
    p = _board(tmp_path, {"U3": "XY1234", "U5": "AP2112K-3.3",
                          "U6": "W25Q32JV"},
               {"+3V3": [("U3", "1", "VDD"), ("U5", "5", "VOUT"),
                         ("U6", "8", "VCC")],
                "GND": [("U3", "2", "VSS"), ("U5", "2", "GND"),
                        ("U6", "4", "GND")],
                "/B0": [("U3", "3", "BOOT0")],
                "/EN": [("U5", "3", "EN")],
                "/D0": [("U6", "5", "DI/IO0")]})
    seen = p["checked"][0]
    assert seen["mcus"] == [] and seen["mcus_unknown"] == ["U3"]
    assert p["nothing_to_judge"] == ("reference/reset_states.yaml has no row "
                                     "for U3 (XY1234; strap pins BOOT0)")
    (v,) = _kinds(p)["mcu_unknown"]
    assert v["refs"] == ["U3"]


def test_sam3_sam4_and_arduino_sku_are_no_row_not_no_mcu(tmp_path):
    """A SAM4L MCU and an Arduino module named by its SKU have no row: the
    coverage line says so. A SAM2695 (a synth chip, not a SAM3/SAM4) stays
    out."""
    p = _board(tmp_path, {"U2": "SAM4LC8A", "U9": "SAM2695",
                          "A1": "ABX00027"},
               {"+3V3": [("U2", "1", "VDDIN"), ("U9", "1", "DVDD"),
                         ("A1", "1", "+3V3")],
                "GND": [("U2", "2", "GND"), ("U9", "2", "DVSS"),
                        ("A1", "2", "GND")]})
    seen = p["checked"][0]
    assert seen["mcus"] == [] and seen["mcus_unknown"] == ["A1", "U2"]
    assert p["nothing_to_judge"].startswith(
        "reference/reset_states.yaml has no row for A1 (ABX00027")


# dev-board carriers: the whole board drawn as one part, its pins named as
# the header prints them (D0.., A0, RX/TX, RST, 3V3/5V/VIN)

def _d1mini(tmp_path, value="WeMos D1 mini", d8_to=None, ohm="10k",
            lib="", fp=""):
    """A D1-mini-style carrier A1: D8 (GPIO15) through R1 to d8_to (None:
    no resistor, D8 left open), D3/D4 bare."""
    comps = {"A1": (value, lib, fp) if lib or fp else value, "R1": ohm}
    nets = {"+3V3": [("A1", "8", "3V3")], "GND": [("A1", "9", "GND")],
            "+5V": [("A1", "10", "5V")],
            "/RST": [("A1", "1", "RST")], "/A0": [("A1", "2", "A0")],
            "/D3": [("A1", "13", "D3")], "/D4": [("A1", "14", "D4")],
            "/D8": [("A1", "16", "D8")], "/D1": [("A1", "5", "D1")],
            "/TX": [("A1", "22", "TX")], "/RX": [("A1", "21", "RX")]}
    if d8_to:
        nets["/D8"].append(("R1", "1", ""))
        nets[d8_to].append(("R1", "2", ""))
    else:
        del comps["R1"]
    return _board(tmp_path, comps, nets)


def test_d1mini_d8_pulled_high_is_strap_level(tmp_path):
    """D8 is GPIO15 behind the board's 10k pull-down: a 10k pull-up on it
    leaves the strap mid-rail, and a 1k one pulls it high, so a flash boot
    is not certain."""
    for ohm in ("10k", "1k"):
        d = tmp_path / ohm
        d.mkdir()
        p = _d1mini(d, d8_to="+3V3", ohm=ohm)
        (v,) = _kinds(p)["strap_level"]
        assert v["strap"] == "IO15" and v["refs"] == ["A1"], ohm
        assert "pin 16" in v["msg"]
        assert p["checked"][0]["mcus"] == ["A1"]


def test_d1mini_d8_low_or_open_passes(tmp_path):
    """The quiet twins: D8 pulled low, or left open (the board's own 10k
    pull-down holds it low); D3/D4 open sit on the board's pull-ups."""
    for to in ("GND", None):
        d = tmp_path / (to or "open")
        d.mkdir()
        p = _d1mini(d, d8_to=to)
        assert p["violations"] == [], (to, p["violations"])
        seen = p["checked"][0]
        assert seen["mcus"] == ["A1"]
        assert "nothing_to_judge" not in p
        io15 = next(f for f in seen["straps"] if f["strap"] == "IO15")
        assert io15["pin"] == "16"


def test_d1mini_found_by_symbol_or_footprint_name(tmp_path):
    """A Value that names no board ("WiFi"): the symbol or footprint names
    the D1 mini, so it is found and the planted D8 pull-up judged."""
    for lib, fp in (("MCU_Module:WeMos_D1_mini", ""),
                    ("", "Module:WEMOS_D1_mini_light")):
        d = tmp_path / ("lib" if lib else "fp")
        d.mkdir()
        p = _d1mini(d, value="WiFi", d8_to="+3V3", ohm="1k", lib=lib, fp=fp)
        if fp:   # a D1 mini lite is another board: no row, not a guess
            assert p["checked"][0]["mcus"] == []
            assert p["checked"][0]["mcus_unknown"] == ["A1"]
            continue
        (v,) = _kinds(p)["strap_level"]
        assert v["strap"] == "IO15"


def test_nodemcu_and_devkitc_carriers_are_found(tmp_path):
    """A NodeMCU's D8 and an ESP32-DevKitC's IO12 pulled high are judged
    through the carrier rows; neither is "no MCU"."""
    d = tmp_path / "nodemcu"
    d.mkdir()
    p = _d1mini(d, value="NodeMCU v3", d8_to="+3V3", ohm="1k")
    (v,) = _kinds(p)["strap_level"]
    assert v["strap"] == "IO15"
    d = tmp_path / "devkitc"
    d.mkdir()
    p = _board(d, {"U1": "ESP32-DevKitC", "R1": "1k"},
               {"+3V3": [("U1", "1", "3V3"), ("R1", "2", "")],
                "GND": [("U1", "14", "GND")],
                "/EN": [("U1", "2", "EN")], "/IO0": [("U1", "25", "IO0")],
                "/IO12": [("U1", "13", "IO12"), ("R1", "1", "")]})
    assert p["checked"][0]["mcus"] == ["U1"]
    assert "IO12" in {v.get("strap") for v in _kinds(p)["strap_level"]}


def test_nano_carrier_is_no_straps_not_no_mcu(tmp_path):
    """An Arduino Nano (and a Pro Mini): an ATmega328 has no boot-strap
    pin, so nothing is found and the coverage line says "no straps", not
    "no MCU" and not "no row"."""
    for value in ("Arduino_Nano_v3.x", "Arduino Pro Mini"):
        d = tmp_path / value.replace(" ", "_")
        d.mkdir()
        p = _board(d, {"A1": value, "R1": "10k"},
                   {"+5V": [("A1", "27", "+5V"), ("R1", "2", "")],
                    "GND": [("A1", "29", "GND")],
                    "/VIN": [("A1", "30", "VIN")],
                    "/RST": [("A1", "28", "~{RESET}")],
                    "/D2": [("A1", "5", "D2"), ("R1", "1", "")],
                    "/D3": [("A1", "6", "D3")], "/D4": [("A1", "7", "D4")],
                    "/A0": [("A1", "19", "A0")]})
        assert p["violations"] == [], (value, p["violations"])
        assert p["checked"][0]["mcus"] == ["A1"]
        assert p["nothing_to_judge"].startswith("no straps: A1 ("), value
        assert "BOOTRST" in p["nothing_to_judge"]


def test_carrier_with_no_row_is_no_row_by_its_pins(tmp_path):
    """A carrier no row names (a DOIT-style ESP32 board: pins D2, D4,
    D5, RX/TX, RST, VIN) is "no row for carrier", not "no MCU"; a
    74HC573 latch and an SRAM (D0..D7, A0..) have no RST and no VIN/3V3/5V
    pin, so they stay out."""
    p = _board(tmp_path, {"U3": "DOIT DevKit V1", "U4": "74HC573",
                          "U5": "IS62C256"},
               {"+3V3": [("U3", "1", "3V3"), ("U4", "20", "VCC"),
                         ("U5", "28", "VCC")],
                "GND": [("U3", "2", "GND"), ("U4", "10", "GND"),
                        ("U5", "14", "GND")],
                "/VIN": [("U3", "15", "VIN")],
                "/RST": [("U3", "16", "RST")],
                "/D2": [("U3", "3", "D2"), ("U4", "2", "D0"),
                        ("U5", "11", "D0")],
                "/D4": [("U3", "4", "D4"), ("U4", "3", "D1"),
                        ("U5", "12", "D1")],
                "/D5": [("U3", "5", "D5"), ("U4", "4", "D2"),
                        ("U5", "13", "D2")],
                "/TX": [("U3", "6", "TX")], "/RX": [("U3", "7", "RX")],
                "/A0": [("U4", "11", "LE"), ("U5", "10", "A0")]})
    seen = p["checked"][0]
    assert seen["mcus"] == [] and seen["mcus_unknown"] == ["U3"]
    assert p["nothing_to_judge"].startswith(
        "reference/reset_states.yaml has no row for U3 (carrier DOIT DevKit"), \
        p["nothing_to_judge"]
    (v,) = _kinds(p)["mcu_unknown"]
    assert v["refs"] == ["U3"]


def _ch32v003(tmp_path, reset_to=()):
    """A CH32V003F4U6 on 5 V as PCB-0024-A draws it: PD7 (its NRST) on a
    10k pull-up, PD1 (its SWIO) on a header, PC0 holding a load's enable."""
    return _board(tmp_path, {"U5": "CH32V003F4U6", "R42": "10k",
                             "R40": "10k", "J5": "Conn_01x03"},
                  {"+5V": [("U5", "4", "VDD_4"), ("R42", "1", "1_1"),
                           ("J5", "1", "1_1")],
                   "GND": [("U5", "21", "VSS_21"), ("R40", "2", "2_2"),
                           ("J5", "3", "3_3")],
                   "/NRST": [("U5", "1", "PD7_1"), ("R42", "2", "2_2"),
                             *reset_to],
                   "/SWIO": [("U5", "15", "PD1_15"), ("J5", "2", "2_2")],
                   "/FIRE": [("U5", "7", "PC0_7"), ("R40", "1", "1_1")]})


def test_ch32v003_reset_on_a_test_point_passes(tmp_path):
    p = _ch32v003(tmp_path, [("TP1", "1", "1_1")])
    assert p["violations"] == [], p["violations"]
    seen = p["checked"][0]
    assert seen["mcus"] == ["U5"] and seen["mcus_unknown"] == []
    assert [w["by"] for w in seen["ways_in"]] == ["test point TP1"]


def test_planted_ch32v003_reset_on_its_pullup_alone_is_found(tmp_path):
    p = _ch32v003(tmp_path)
    assert list(_kinds(p)) == ["reset_unreachable"], p["violations"]
    assert _kinds(p)["reset_unreachable"][0]["pin"] == "1"


def _stm32g030(tmp_path, reset_to=(), value="STM32G030F6P6TR", swclk_to=()):
    """An STM32G030 in TSSOP-20 on 3.3 V as PCB-0015-A draws it: NRST on
    100n, SWDIO on PA13 and SWCLK on the pin that also bonds PA15 and BOOT0,
    both on a header, no resistor on either."""
    return _board(tmp_path, {"U2": value, "C1": "100n", "R9": "10k",
                             "J3": "Conn_01x04"},
                  {"+3V3": [("U2", "4", "VDD/VDDA_4"), ("J3", "1", "1_1"),
                            ("R9", "1", "1_1")],
                   "GND": [("U2", "5", "VSS/VSSA_5"), ("C1", "2", "2_2"),
                           ("J3", "4", "4_4")],
                   "/NRST": [("U2", "6", "NRST_6"), ("C1", "1", "1_1"),
                             *reset_to],
                   "/SWDIO": [("U2", "18", "PA13_18"), ("J3", "2", "2_2")],
                   "/SWCLK": [("U2", "19", "PA15/PA14-BOOT0_19"),
                              ("J3", "3", "3_3"), *swclk_to]})


def test_stm32g030_is_judged_and_its_shared_boot0_is_no_strap(tmp_path):
    """The factory option bits (nBOOT_SEL = 1) make the chip ignore BOOT0,
    so even SWCLK pulled up doesn't change what it boots."""
    for swclk_to in ((), [("R9", "2", "2_2")]):
        p = _stm32g030(tmp_path, [("TP1", "1", "1_1")], swclk_to=swclk_to)
        assert p["violations"] == [], p["violations"]
        seen = p["checked"][0]
        assert seen["mcus"] == ["U2"] and seen["mcus_unknown"] == []


def test_planted_stm32g030_reset_on_its_capacitor_alone_is_found(tmp_path):
    p = _stm32g030(tmp_path)
    assert list(_kinds(p)) == ["reset_unreachable"], p["violations"]
    assert _kinds(p)["reset_unreachable"][0]["pin"] == "6"


def test_stm32g0_parts_with_other_manuals_stay_unknown(tmp_path):
    p = _stm32g030(tmp_path, [("TP1", "1", "1_1")], value="STM32G071F8P6")
    assert p["checked"][0]["mcus_unknown"] == ["U2"]
