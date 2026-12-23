"""check_fw's clock_source_absent (hive-pcb-flow #1643): the firmware or
constraints.json runs a microcontroller from an external clock the board
doesn't carry. Hand-written netlists and firmware, so no KiCad and no fw."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_fw  # noqa: E402
import mcu_clocks  # noqa: E402

PARTS = {"U1": "STM32F103C8T6", "Y1": "8MHz Crystal", "R1": "220", "R9": "1M", "TP1": "TestPoint",
         "J1": "Conn_01x04", "U3": "SIT8008 oscillator", "U5": "LM358"}
RAILS = {"+3V3": [("U1", "24", "VDD_1", "power_in")],
         "GND": [("U1", "23", "VSS_1", "power_in"), ("Y1", "3", "", "passive"), ("Y1", "1", "", "passive")]}
OSC = ("U1", "5", "PD0-OSC_IN", "input")
LSE = ("U1", "3", "PC14-OSC32_IN", "bidirectional")

IOC = "Mcu.UserName=STM32F103C8Tx\nPD0-OSC_IN.Mode=HSE-External-Oscillator\n"
IOC_BYPASS = "Mcu.UserName=STM32F103C8Tx\nPD0-OSC_IN.Mode=HSE-External-Clock-Source\n"
C_HSE = "void clk(void) {\n  RCC->CR |= RCC_CR_HSEON;\n}\n"


def board(tmp_path: Path, nets: dict, parts: dict | None = None, dnp=(), cons=None) -> Path:
    """tmp_path/boards/demo with a netlist; the .kicad_pcb is a name only."""
    b = tmp_path / "boards" / "demo"
    b.mkdir(parents=True, exist_ok=True)
    (tmp_path / ".git").mkdir(exist_ok=True)
    vals = {**PARTS, **(parts or {})}
    nets = {**RAILS, **nets}
    refs = sorted({m[0] for ms in nets.values() for m in ms})
    out = ["(export (version \"E\")", " (components"]
    for r in refs:
        prop = ' (property (name "dnp"))' if r in dnp else ""
        out.append(f'  (comp (ref "{r}") (value "{vals.get(r, "x")}"){prop})')
    out += [" )", " (nets"]
    for i, (name, ms) in enumerate(nets.items(), 1):
        nodes = " ".join(f'(node (ref "{r}") (pin "{p}") (pinfunction "{f}") (pintype "{t}"))'
                         for r, p, f, t in ms)
        out.append(f'  (net (code "{i}") (name "{name}") {nodes})')
    out += [" )", ")"]
    (b / "demo.net").write_text("\n".join(out) + "\n", encoding="utf-8")
    (b / "demo.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")
    if cons is not None:
        (b / "constraints.json").write_text(json.dumps(cons), encoding="utf-8")
    return b


def firmware(tmp_path: Path, name: str, text: str) -> Path:
    f = tmp_path / "firmware" / "demo" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    return f


def run(b: Path, *extra, mode="--pcb") -> tuple[int, dict]:
    out = b / "out.json"
    target = b / "demo.kicad_pcb" if mode == "--pcb" else b
    rc = check_fw.main([mode, str(target), "--out", str(out), *extra])
    return rc, json.loads(out.read_text(encoding="utf-8"))


def absent(rep: dict) -> list[dict]:
    vs = [v for v in rep["violations"] if v["check"] == v.get("kind") == "clock_source_absent"]
    # check_fw's own finding, not fw's: score_checks drops a mutant's hit
    # whose source isn't the check's name
    assert all(v["source"] == "check_fw" for v in vs)
    return vs


def p(ref, pin="2", func="", kind="passive"):
    return ref, pin, func, kind


# -- what the firmware selects ----------------------------------------------------

@pytest.mark.parametrize("name, text, line", [
    ("demo.ioc", IOC, 2),
    ("main.c", C_HSE, 2),
    ("main.c", "o.HSEState = RCC_HSE_ON;\n", 1),
    ("src/clock.c", "LL_RCC_HSE_Enable();\n", 1),
])
def test_an_hse_nothing_feeds_is_an_error(tmp_path, name, text, line):
    b = board(tmp_path, {"/OSC": [OSC, p("TP1", "1")]})
    firmware(tmp_path, name, text)
    rc, rep = run(b)
    assert rc == 1, rep
    v, = absent(rep)
    assert v["severity"] == "error" and v["refs"] == ["U1"] and v["net"] == "/OSC"
    assert v["selected_by"] == f"demo/{name}:{line}"
    assert "pin 5" in v["msg"]


@pytest.mark.parametrize("name, text", [("demo.ioc", IOC), ("main.c", C_HSE)])
def test_an_hse_with_its_crystal_passes(tmp_path, name, text):
    b = board(tmp_path, {"/OSC": [OSC, p("Y1")]})
    firmware(tmp_path, name, text)
    rc, rep = run(b)
    assert rc == 0, rep
    assert absent(rep) == []
    c, = rep["clocks"]
    assert (c["ref"], c["clock"], c["from"]) == ("U1", "hse", "Y1")


def test_comments_and_vendor_code_select_nothing(tmp_path):
    b = board(tmp_path, {"/OSC": [OSC, p("TP1", "1")]})
    firmware(tmp_path, "main.c", "// RCC->CR |= RCC_CR_HSEON;\n/* o.HSEState = RCC_HSE_ON; */\n")
    firmware(tmp_path, "Drivers/hal_rcc.c", C_HSE)
    rc, rep = run(b)
    assert rc == 0 and rep["violations"] == [] and rep["clocks"] == []
    assert rep["status"] == "no_data" or rep.get("nothing_to_judge"), rep


def test_a_selection_inside_an_if_is_not_judged(tmp_path):
    b = board(tmp_path, {"/OSC": [OSC, p("TP1", "1")]})
    firmware(tmp_path, "main.c", "#ifdef USE_HSE\nRCC->CR |= RCC_CR_HSEON;\n#endif\n")
    _rc, rep = run(b)
    assert absent(rep) == []
    assert any("#if" in n and "mcu_clocks" in n for n in map(str, rep["not_judged"])), rep


@pytest.mark.parametrize("text, target, sel", [
    ('CONFIG_IDF_TARGET="esp32s3"\nCONFIG_RTC_CLK_SRC_EXT_CRYS=y\n', "esp32s3", ("crystal", 2)),
    ("CONFIG_ESP32_RTC_CLK_SRC_EXT_CRYS=y\n", "", ("crystal", 1)),
    ("CONFIG_ESP32S3_RTC_CLK_SRC_EXT_OSC=y\n", "", ("bypass", 1)),
    ("CONFIG_RTC_CLK_SRC_INT_RC=y\n# CONFIG_RTC_CLK_SRC_EXT_CRYS is not set\n", "", None),
])
def test_sdkconfig(text, target, sel):
    assert mcu_clocks.read_sdkconfig(text) == (target, sel)


@pytest.mark.parametrize("value, pin, wrong", [
    ("ESP32-S3FH4R2", "XTAL_32K_P", "GPIO1"),
    ("ESP32-D0WD-V3", "32K_XP", "GPIO1"),
])
def test_an_esp32_on_its_external_32k_crystal(tmp_path, value, pin, wrong):
    target = "esp32s3" if "S3" in value else "esp32"
    osc = ("U1", "21", pin, "bidirectional")
    firmware(tmp_path, "sdkconfig", f'CONFIG_IDF_TARGET="{target}"\nCONFIG_RTC_CLK_SRC_EXT_CRYS=y\n')
    b = board(tmp_path, {"/X32": [osc, p("TP1", "1")], "/N": [("U1", "6", wrong, "bidirectional"), p("Y1")]},
              {"U1": value})
    rc, rep = run(b)
    v, = absent(rep)
    assert rc == 1 and v["clock"] == "lse" and v["pin"] == "21"
    b = board(tmp_path, {"/X32": [osc, p("Y1")]}, {"U1": value})
    assert absent(run(b)[1]) == []


def test_an_sdkconfig_for_another_esp32_is_not_judged(tmp_path):
    firmware(tmp_path, "sdkconfig", 'CONFIG_IDF_TARGET="esp32c3"\nCONFIG_RTC_CLK_SRC_EXT_CRYS=y\n')
    b = board(tmp_path, {"/X32": [("U1", "21", "XTAL_32K_P", "bidirectional"), p("TP1", "1")]},
              {"U1": "ESP32-S3FH4R2"})
    _rc, rep = run(b)
    assert absent(rep) == [] and any("mcu_clocks" in str(n) for n in rep["not_judged"])


@pytest.mark.parametrize("opt, kinds", [("XTAL", 1), ("RC", 0), ("SYNTH", 0)])
def test_zephyr_nrf(tmp_path, opt, kinds):
    firmware(tmp_path, "prj.conf", f"CONFIG_CLOCK_CONTROL_NRF_K32SRC_{opt}=y\n")
    b = board(tmp_path, {"/XL1": [("U1", "D2", "P0.00/XL1", "bidirectional"), p("TP1", "1")]},
              {"U1": "nRF52840-QIAA"})
    assert len(absent(run(b)[1])) == kinds


@pytest.mark.parametrize("value, first", [
    ("ESP32-D0WD-V3", "32K_XP"), ("ESP32-PICO-D4", "32K_XP"), ("ESP32-WROOM-32E", "32K_XP"),
    ("ESP32-S3-MINI-1", "XTAL_32K_P"), ("ESP32-C6-WROOM-1", "XTAL_32K_P")])
def test_the_esp32_rows(value, first):
    rows = mcu_clocks.load_mcu_pins()["oscillators"]
    row = mcu_clocks._osc_row({"value": value}, rows)
    assert not row.get("generic") and first in {n for g in row["lse"] for n in g}, row


def test_a_newer_esp32_is_not_the_first_one():
    rows = mcu_clocks.load_mcu_pins()["oscillators"]
    classic = mcu_clocks._osc_row({"value": "ESP32-D0WD-V3"}, rows)
    for v in ("ESP32-H4", "ESP32-H21", "ESP32-S31"):
        assert mcu_clocks._osc_row({"value": v}, rows) is not classic, v
        assert mcu_clocks._esp(v) == v.replace("-", ""), v


# -- what the pin reaches ----------------------------------------------------------

CONS = {"mcu_clocks": [{"ref": "U1", "clock": "hse"}]}
BYPASS = {"mcu_clocks": [{"ref": "U1", "clock": "hse", "mode": "bypass"}]}


def test_a_crystal_behind_a_series_resistor_counts(tmp_path):
    b = board(tmp_path, {"/OSC": [OSC, p("R1", "1")], "/XT": [p("R1"), p("Y1")]}, cons=CONS)
    rc, rep = run(b)
    assert rc == 0 and rep["clocks"][0]["from"] == "Y1", rep


def test_a_crystal_across_a_megohm_or_a_rail_does_not_count(tmp_path):
    b = board(tmp_path, {"/OSC": [OSC, p("R9", "1")], "/XT": [p("R9"), p("Y1")]}, cons=CONS)
    assert len(absent(run(b)[1])) == 1
    b = board(tmp_path, {"/OSC": [OSC, p("R1", "1")], "GND": [*RAILS["GND"], p("R1")]}, cons=CONS)
    assert len(absent(run(b)[1])) == 1


def test_an_unfitted_crystal_is_named(tmp_path):
    b = board(tmp_path, {"/OSC": [OSC, p("Y1")]}, dnp=("Y1",), cons=CONS)
    v, = absent(run(b)[1])
    assert "Y1 not fitted" in v["msg"]


def test_an_open_pin(tmp_path):
    b = board(tmp_path, {"unconnected-(U1-PD0-OSC_IN-Pad5)": [OSC]}, cons=CONS)
    v, = absent(run(b)[1])
    assert "is not connected" in v["msg"] and v["net"] is None


def test_bypass_takes_an_oscillator_or_a_connector_and_a_crystal_mode_no_connector(tmp_path):
    for part in (("U3", "3", "OUT", "output"), p("J1", "1")):
        b = board(tmp_path, {"/OSC": [OSC, part]}, cons=BYPASS)
        assert absent(run(b)[1]) == [], part
    b = board(tmp_path, {"/OSC": [OSC, p("J1", "1")]}, cons=CONS)
    assert len(absent(run(b)[1])) == 1
    b = board(tmp_path, {"/OSC": [OSC, p("TP1", "1")]}, cons=BYPASS)
    assert "reaches no clock source" in absent(run(b)[1])[0]["msg"]


def test_the_ioc_bypass_mode_is_read(tmp_path):
    firmware(tmp_path, "demo.ioc", IOC_BYPASS)
    b = board(tmp_path, {"/OSC": [OSC, p("J1", "1")]})
    rc, rep = run(b)
    assert rc == 0 and rep["clocks"][0]["mode"] == "bypass"


# -- constraints.json mcu_clocks ----------------------------------------------------

def test_constraints_overrule_the_firmware(tmp_path):
    firmware(tmp_path, "demo.ioc", IOC)
    b = board(tmp_path, {"/OSC": [OSC, p("TP1", "1")]},
              cons={"mcu_clocks": [{"ref": "U1", "clock": "hse", "mode": "internal"}]})
    rc, rep = run(b)
    assert rc == 0 and absent(rep) == []


def test_constraints_alone_judge_the_lse(tmp_path):
    b = board(tmp_path, {"/LED": [LSE, p("R1", "1")]}, cons={"mcu_clocks": [{"ref": "U1", "clock": "lse"}]})
    v, = absent(run(b)[1])
    assert v["clock"] == "lse" and v["pin"] == "3" and v["net"] == "/LED"


def test_an_unknown_ref_and_a_part_with_no_such_pin_are_not_judged(tmp_path):
    b = board(tmp_path, {"/A": [("U5", "1", "OUT", "output"), OSC]},
              cons={"mcu_clocks": [{"ref": "U7", "clock": "hse"}, {"ref": "U5", "clock": "hse"}]})
    _rc, rep = run(b)
    notes = " ".join(map(str, rep["not_judged"]))
    assert absent(rep) == [] and "U7 is not on the board" in notes and "no pin of U5" in notes


@pytest.mark.parametrize("bad", [{"ref": "U1", "clock": "hse"}, [{"ref": "U1"}], ["hse"],
                                 [{"ref": "U1", "clock": "hse", "mode": "ceramic"}]])
def test_a_malformed_entry_is_exit_2(tmp_path, bad):
    b = board(tmp_path, {"/OSC": [OSC]}, cons={"mcu_clocks": bad})
    assert check_fw.main(["--pcb", str(b / "demo.kicad_pcb"), "--out", str(b / "o.json")]) == 2


def test_two_parts_of_a_family_ask_for_the_key(tmp_path):
    firmware(tmp_path, "main.c", C_HSE)
    nets = {"/OSC": [OSC, p("TP1", "1")], "/OSC2": [("U2", "5", "PD0-OSC_IN", "input"), p("Y1")]}
    b = board(tmp_path, nets, {"U2": "STM32F103C8T6"})
    _rc, rep = run(b)
    assert absent(rep) == [] and any("U1, U2" in str(n) for n in rep["not_judged"])


# -- where the firmware is -----------------------------------------------------------

def test_firmware_folders(tmp_path):
    b = board(tmp_path, {"/OSC": [OSC]})
    assert mcu_clocks.firmware_dirs(b) == []
    (b / "state.json").write_text("{}", encoding="utf-8")
    up = firmware(tmp_path, "main.c", C_HSE).parent
    assert mcu_clocks.firmware_dirs(b) == [up]
    assert mcu_clocks.firmware_dirs(b / "demo.kicad_pcb") == [up]
    own = b / "firmware"
    own.mkdir()
    assert mcu_clocks.firmware_dirs(b) == [own]


def test_another_boards_firmware_is_left_alone(tmp_path):
    b = board(tmp_path, {"/OSC": [OSC]})
    (tmp_path / "firmware" / "other").mkdir(parents=True)
    assert mcu_clocks.firmware_dirs(b) == []


def test_the_firmware_flag(tmp_path):
    b = board(tmp_path, {"/OSC": [OSC, p("TP1", "1")]})
    fw = tmp_path / "elsewhere"
    fw.mkdir()
    (fw / "demo.ioc").write_text(IOC, encoding="utf-8")
    rc, rep = run(b, "--firmware", str(fw))
    assert rc == 1 and len(absent(rep)) == 1
    assert check_fw.main(["--pcb", str(b / "demo.kicad_pcb"), "--firmware", str(tmp_path / "none"),
                          "--out", str(b / "o.json")]) == 2


# -- the whole-board mode -------------------------------------------------------------

def test_board_mode_judges_an_stm32_with_no_fw(tmp_path):
    """No ESP32, so fw has nothing to do: the clock still fails the board."""
    b = board(tmp_path, {"/OSC": [OSC, p("TP1", "1")]}, cons=CONS)
    rc, rep = run(b, mode="--board")
    assert rc == 1 and len(absent(rep)) == 1
    b = board(tmp_path, {"/OSC": [OSC, p("Y1")]}, cons=CONS)
    rc, rep = run(b, mode="--board")
    assert rc == 0 and rep["clocks"][0]["from"] == "Y1"


def test_board_mode_keeps_the_clock_when_fw_cannot_run(tmp_path):
    osc = ("U1", "21", "XTAL_32K_P", "bidirectional")
    b = board(tmp_path, {"/X32": [osc, p("TP1", "1")]}, {"U1": "ESP32-S3FH4R2"},
              cons={"mcu_clocks": [{"ref": "U1", "clock": "lse"}]})
    rc, rep = run(b, "--fw", str(tmp_path / "no-fw"), mode="--board")
    assert rc == 1 and len(absent(rep)) == 1
    assert rep["not_judged"]
