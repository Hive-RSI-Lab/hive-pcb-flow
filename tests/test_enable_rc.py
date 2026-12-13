"""check_straps enable_rc (#1571): an ESP32-family EN with a bare pull-up.
Espressif's hardware design guidelines want an RC delay on CHIP_PU/CHIP_EN
(usually 10 kΩ and 1 µF), or a reset chip, so the chip leaves reset only
after its supply settles. Each planted fault has its quiet twin."""
from __future__ import annotations

from test_straps_modules import _board, _kinds


def _esp32(tmp_path, value="ESP32-WROOM-32E", en="EN", caps=(), pull="10k",
           extra=None, en_net="/EN"):
    """U1 with IO0 pulled up (so the straps pass) and EN through R1 `pull`
    to +3V3 (None: no R1), plus one capacitor per value in `caps` from EN to
    GND. extra: {net: [(ref, pin, func)]} added to the nets, {ref: value}
    under "comps"."""
    comps = {"U1": value, "R2": "10k"}
    nets = {"+3V3": [("U1", "2", "3V3"), ("R2", "2", "")],
            "GND": [("U1", "1", "GND")],
            en_net: [("U1", "3", en)],
            "/IO0": [("U1", "25", "IO0"), ("R2", "1", "")]}
    if pull:
        comps["R1"] = pull
        nets[en_net].append(("R1", "1", ""))
        nets["+3V3"].append(("R1", "2", ""))
    for i, c in enumerate(caps):
        ref = f"C{i + 1}"
        comps[ref] = c
        nets[en_net].append((ref, "1", ""))
        nets["GND"].append((ref, "2", ""))
    for net, nodes in (extra or {}).items():
        if net == "comps":
            comps.update(nodes)
        else:
            nets.setdefault(net, []).extend(nodes)
    return _board(tmp_path, comps, nets)


def test_bare_pull_up_on_en_warns(tmp_path):
    k = _kinds(_esp32(tmp_path))
    [v] = k["enable_rc"]
    assert v["severity"] == "warning"
    assert v["refs"] == ["R1", "U1"]
    assert "no capacitor to ground" in v["msg"]
    assert "10 kΩ and 1 µF" in v["msg"]


def test_ten_k_and_one_u_is_quiet(tmp_path):
    p = _esp32(tmp_path, caps=("1u",))
    assert "enable_rc" not in _kinds(p)
    [f] = p["checked"][0]["enables"]
    assert f["rc_ms"] == 10.0


def test_ten_k_and_100n_is_one_ms_and_quiet(tmp_path):
    assert "enable_rc" not in _kinds(_esp32(tmp_path, caps=("100n",)))


def test_too_small_a_cap_warns_with_its_rc(tmp_path):
    [v] = _kinds(_esp32(tmp_path, caps=("10n",)))["enable_rc"]
    assert v["rc_ms"] == 0.1
    assert "RC = 0.1 ms" in v["msg"]


def test_en_tied_straight_to_the_rail_warns(tmp_path):
    p = _esp32(tmp_path, pull=None, en_net="+3V3")
    [v] = _kinds(p)["enable_rc"]
    assert "tied straight to +3V3" in v["msg"]


def test_a_supervisor_on_en_is_quiet(tmp_path):
    p = _esp32(tmp_path, extra={"comps": {"U2": "TPS3839"},
                                "/EN": [("U2", "3", "RESET")]})
    assert "enable_rc" not in _kinds(p)
    [f] = p["checked"][0]["enables"]
    assert f["driven_by"] == ["U2.3 (TPS3839)"]


def test_an_auto_reset_transistor_and_button_still_warn(tmp_path):
    """The USB bridge's DTR/RTS transistor and the reset button only pull EN
    low; they don't delay its rise."""
    p = _esp32(tmp_path, extra={"comps": {"Q1": "MMBT3904", "SW1": "RESET"},
                                "/EN": [("Q1", "3", "C"), ("SW1", "1", "")]})
    assert len(_kinds(p)["enable_rc"]) == 1


def test_esp32_c3_chip_en_is_judged(tmp_path):
    k = _kinds(_esp32(tmp_path, value="ESP32-C3-MINI-1", en="CHIP_EN"))
    assert len(k["enable_rc"]) == 1


def test_a_floating_en_is_left_to_pin_state(tmp_path):
    assert "enable_rc" not in _kinds(_esp32(tmp_path, pull=None))


def test_a_devkit_carrier_is_not_judged(tmp_path):
    p = _esp32(tmp_path, value="ESP32-DevKitC")
    assert "enable_rc" not in _kinds(p)
