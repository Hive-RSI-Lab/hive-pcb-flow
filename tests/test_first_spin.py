"""check_observability.py (what a board can read of itself) and
first_spin.py (is every first-spin finding answered).

A synthetic board: an MCU reading VBUS through a divider and +3V3 directly
through a series resistor, a buck whose own FB divider must not count as
reading +5V, a test point on +5V, a blind +12V, an amp whose FAULT reaches
a GPIO and whose OTW goes to a pull-up only, and a CH340 console. Then
first_spin.py over two domain reviews in the hifi-receiver-2 shape.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_observability as co  # noqa: E402
import first_spin  # noqa: E402

MCU_PINS = {"1": ("+3V3", "VDD"), "2": ("GND", "GND"),
            "3": ("/VBUS_SENSE", "IO34"), "4": ("/V33_SENSE", "IO35"),
            "5": ("/AMP_FAULT", "IO4"), "6": ("/D0", "IO5"), "7": ("/D1", "IO12"),
            "8": ("/D2", "IO13"), "9": ("/D3", "IO14"), "10": ("/D4", "IO15")}
BOARD = [
    ("U1", "ESP32-WROVER-E", "Module", MCU_PINS),
    ("R1", "100k", "R_0402", {"1": ("VBUS", ""), "2": ("/VBUS_SENSE", "")}),
    ("R2", "10k", "R_0402", {"1": ("/VBUS_SENSE", ""), "2": ("GND", "")}),
    ("R3", "10k", "R_0402", {"1": ("+3V3", ""), "2": ("/V33_SENSE", "")}),
    ("R7", "10k", "R_0402", {"1": ("/V33_SENSE", ""), "2": ("GND", "")}),
    ("R8", "10k", "R_0402", {"1": ("+3V3", ""), "2": ("/D0", "")}),
    ("U2", "TPS54302", "SOT-23-6", {"1": ("GND", "GND"), "3": ("VBUS", "VIN"),
                                    "4": ("/FB5", "FB")}),
    ("R4", "100k", "R_0402", {"1": ("+5V", ""), "2": ("/FB5", "")}),
    ("R5", "15k", "R_0402", {"1": ("/FB5", ""), "2": ("GND", "")}),
    ("TP1", "TP", "TestPoint_Pad_D1.0mm", {"1": ("+5V", "1")}),
    ("C1", "10uF", "C_0805", {"1": ("+12V", ""), "2": ("GND", "")}),
    ("U3", "TPA3118", "HTSSOP-32", {"1": ("+12V", "PVCC"), "2": ("GND", "GND"),
                                    "3": ("/AMP_FAULT", "~{FAULT}"),
                                    "4": ("/AMP_OTW", "OTW")}),
    ("R6", "10k", "R_0402", {"1": ("+3V3", ""), "2": ("/AMP_OTW", "")}),
    ("U4", "CH340C", "SOIC-16", {"1": ("+3V3", "VCC"), "2": ("GND", "GND"),
                                 "3": ("/TXD", "TXD")}),
    ("D1", "LED red", "LED_SMD:LED_0603", {"1": ("GND", "K"),
                                           "2": ("/LED_A", "A")}),
    ("R20", "1k", "R_0402", {"1": ("+3V3", ""), "2": ("/LED_A", "")}),
]
NO_LED = [b for b in BOARD if b[0] not in ("D1", "R20")]


def write_net(path: Path, board=BOARD) -> Path:
    comps, nets = [], {}
    for ref, value, fp, pins in board:
        comps.append(f'(comp (ref "{ref}") (value "{value}") '
                     f'(footprint "{fp}"))')
        for pin, (net, fn) in pins.items():
            nets.setdefault(net, []).append(
                f'(node (ref "{ref}") (pin "{pin}") (pinfunction "{fn}") '
                f'(pintype "passive"))')
    body = "\n".join(f'(net (code "{i}") (name "{n}") {" ".join(nd)})'
                     for i, (n, nd) in enumerate(sorted(nets.items()), 1))
    path.write_text(f'(export (version "E") (components {" ".join(comps)}) '
                    f'(nets {body}))\n', encoding="utf-8")
    return path


def run_obs(tmp_path, board=BOARD, *extra):
    net = write_net(tmp_path / "b.net", board)
    out = tmp_path / "obs.json"
    code = co.main(["--net", str(net), "--rail", "VBUS=20", "--out", str(out),
                    *extra])
    return code, json.loads(out.read_text(encoding="utf-8"))


def test_rails_status_and_console(tmp_path):
    code, rep = run_obs(tmp_path)
    assert code == 1                       # +12V blind, OTW unwatched
    rails = {r["net"]: r for r in rep["rails"]}
    assert rails["VBUS"]["status"] == "self"
    assert rails["VBUS"]["paths"][0]["via"] == ["R1"]
    assert rails["VBUS"]["paths"][0]["pin"] == "U1.3(IO34)"
    assert rails["+3V3"]["status"] == "self"
    # the buck's FB divider regulates +5V, it does not report it
    assert rails["+5V"]["status"] == "test_point"
    assert rails["+5V"]["test_points"] == ["TP1"]
    assert rails["+12V"]["status"] == "blind"
    st = {s["fn"]: s for s in rep["status_pins"]}
    assert st["FAULT"]["status"] == "watched"
    assert st["FAULT"]["watchers"] == ["U1.5(IO4)"]
    assert st["OTW"]["status"] == "unwatched"
    assert rep["mcus"] == ["U1"]
    assert rep["console"]["usb_uart"] == ["U4"]
    kinds = sorted(v["check"] for v in rep["violations"])
    assert kinds == ["rail_blind", "status_unwatched"]
    assert rep["summary"]["rails"] == {"self": 2, "test_point": 1, "blind": 1}


def test_a_pull_up_is_not_a_reading(tmp_path):
    """R8 pulls IO5 up to +3V3: without the R7 divider bottom, +3V3 is not
    read by anything (a pull-up reads logic, not the rail)."""
    _, rep = run_obs(tmp_path, [b for b in BOARD if b[0] != "R7"])
    r33 = next(r for r in rep["rails"] if r["net"] == "+3V3")
    assert r33["status"] == "blind", r33["paths"]


def test_an_expander_watches_status_but_reads_no_rail(tmp_path):
    exp = ("U6", "TCA9539PWR", "TSSOP-24",
           {**{str(i): (f"/E{i}", f"P{i:02d}") for i in range(10, 18)},
            "1": ("/AMP_OTW", "P00"), "2": ("/VBUS_SENSE", "P01")})
    board = [b for b in BOARD if b[0] not in ("U1", "U4")] + [exp]
    _, rep = run_obs(tmp_path, board)
    assert rep["mcus"] == [] and rep["expanders"] == ["U6"]
    st = {s["fn"]: s for s in rep["status_pins"]}
    assert st["OTW"]["status"] == "watched"
    vbus = next(r for r in rep["rails"] if r["net"] == "VBUS")
    assert vbus["status"] == "blind"


def test_no_console_and_no_mcu(tmp_path):
    no_bridge = [b for b in BOARD if b[0] != "U4"]
    _, rep = run_obs(tmp_path, no_bridge)
    assert "no_console" in {v["check"] for v in rep["violations"]}
    no_mcu = [b for b in BOARD if b[0] not in ("U1", "U4")]
    _, rep = run_obs(tmp_path, no_mcu)
    assert rep["mcus"] == [] and rep["summary"]["has_mcu"] is False
    assert "no_console" not in {v["check"] for v in rep["violations"]}
    msg = next(v["msg"] for v in rep["violations"] if v["net"] == "VBUS")
    assert "no MCU" in msg


def test_native_usb_on_gpio_named_pins_is_a_console(tmp_path):
    """An ESP32-S3 symbol names its native USB pins GPIO19/GPIO20: the MCU
    reaches the USB-C connector's D+/D- (D- through a 22R) and has a
    console (#1581)."""
    mcu = ("U1", "ESP32-S3-WROOM-1", "Module",
           {**MCU_PINS, "11": ("/USB_DM", "GPIO19"),
            "12": ("/USB_DP", "GPIO20")})
    usb = ("J1", "USB_C_Receptacle", "USB_C",
           {"A6": ("/USB_DP", "D+"), "B6": ("/USB_DP", "D+"),
            "A7": ("/CONN_DM", "D-"), "B7": ("/CONN_DM", "D-"),
            "A1": ("GND", "GND")})
    r = ("R9", "22", "R_0402", {"1": ("/CONN_DM", ""), "2": ("/USB_DM", "")})
    base = [b for b in BOARD if b[0] not in ("U1", "U4")]
    _, rep = run_obs(tmp_path, base + [mcu, usb, r])
    assert rep["console"]["native_usb"] == ["U1"]
    assert "no_console" not in {v["check"] for v in rep["violations"]}
    # the planted fault: the connector wired to nothing on the MCU
    lone = ("J1", "USB_C_Receptacle", "USB_C",
            {"A6": ("/J_DP", "D+"), "A7": ("/J_DM", "D-"), "A1": ("GND", "GND")})
    _, rep = run_obs(tmp_path, base + [mcu, lone])
    assert rep["console"]["native_usb"] == []
    assert "no_console" in {v["check"] for v in rep["violations"]}


def _leds(tmp_path, *parts, base=NO_LED):
    """(LED facts {ref: (lit_by, from)}, the no_indicator warnings)"""
    _, rep = run_obs(tmp_path, [*base, *parts])
    return ({i["ref"]: (i["lit_by"], i["from"]) for i in rep["indicators"]},
            [v for v in rep["violations"] if v["check"] == "no_indicator"])


def _r(ref, a, b):
    return (ref, "1k", "R_0402", {"1": (a, ""), "2": (b, "")})


def _d(ref, k, a, value="LED green", fp="LED_SMD:LED_0603"):
    return (ref, value, fp, {"1": (k, "K"), "2": (a, "A")})


def test_a_board_with_no_led_is_told(tmp_path):
    """#1625: the power LED clears it, and taking the LED off brings one
    warning back."""
    leds, w = _leds(tmp_path, base=BOARD)
    assert leds == {"D1": ("power", "+3V3")} and w == []
    leds, w = _leds(tmp_path)
    assert leds == {} and len(w) == 1
    assert w[0]["severity"] == "warning"
    assert "no LED on the board" in w[0]["msg"] and "GPIO" in w[0]["msg"]
    # no IC (a terminator, an adapter): nothing to indicate
    _, w = _leds(tmp_path, base=[b for b in NO_LED if b[0][0] in "RC"])
    assert w == []


def test_what_lights_an_led(tmp_path):
    # a GPIO sinking it, straight
    leds, w = _leds(tmp_path, _r("R20", "+3V3", "/A"), _d("D1", "/D4", "/A"))
    assert leds == {"D1": ("gpio", "U1.10")} and w == []
    # a charger's open-drain pin, and a transistor
    chg = ("U7", "TP4056", "SOP-8", {"1": ("/CHG", "CHRG"), "2": ("GND", "GND")})
    leds, w = _leds(tmp_path, chg, _r("R20", "+5V", "/A"), _d("D1", "/CHG", "/A"))
    assert leds == {"D1": ("status", "U7.1")} and w == []
    q = ("Q1", "2N7002", "SOT-23", {"1": ("/D4", "G"), "2": ("GND", "S"),
                                    "3": ("/QD", "D")})
    leds, w = _leds(tmp_path, q, _r("R20", "+5V", "/A"), _d("D1", "/QD", "/A"))
    assert leds == {"D1": ("status", "Q1.3")} and w == []
    # a refdes that is no D at all (an outside board's `status_led1`)
    leds, w = _leds(tmp_path, _r("R20", "/D4", "/A"),
                    _d("status_led1", "GND", "/A", "LED"))
    assert leds == {"status_led1": ("gpio", "U1.10")} and w == []
    # a WS2812 counts by its data pin, not by its supply pins
    def ws(din):
        return ("D1", "WS2812B", "LED_WS2812B", {
            "1": ("+5V", "VDD"), "3": ("GND", "VSS"), "4": (din, "DIN"),
            "2": ("/DO", "DOUT")})
    leds, w = _leds(tmp_path, _r("R20", "/D4", "/PIX"), ws("/PIX"))
    assert leds == {"D1": ("gpio", "U1.10")} and w == []
    leds, w = _leds(tmp_path, ws("/PIX"))
    assert leds == {"D1": ("unlit", None)} and len(w) == 1


def test_an_led_that_cannot_light_does_not_count(tmp_path):
    # the resistor goes nowhere; both ends on the rail
    for a, k in (("/A", "GND"), ("+3V3", "+3V3")):
        leds, w = _leds(tmp_path, _r("R20", "/NOWHERE", "/A"), _d("D1", k, a))
        assert leds == {"D1": ("unlit", None)}, (a, k)
        assert len(w) == 1 and w[0]["refs"] == ["D1"]
    # a TVS, and a resistor whose value names an LED, are no LED
    leds, w = _leds(tmp_path, _d("D2", "+3V3", "GND", "SMF5.0A", "SOD-123"),
                    ("R21", "1k (power LED)", "R_0402",
                     {"1": ("+3V3", ""), "2": ("GND", "")}))
    assert leds == {} and len(w) == 1


def test_a_panel_led_on_a_cable_counts_when_a_gpio_drives_it(tmp_path):
    def j(net):
        return ("J5", "Conn_01x04", "JST", {"1": (net, "Pin_1"),
                                            "2": ("GND", "Pin_2")})
    leds, w = _leds(tmp_path, _r("R20", "/D4", "/pad/LED_RAIN"),
                    j("/pad/LED_RAIN"))
    assert leds == {"J5": ("cable", "U1.10")} and w == []
    # a lighting output (no GPIO behind it) and a net that is no LED
    for net in ("/LED1_A", "/SENSOR_CABLED"):
        leds, w = _leds(tmp_path, j(net), *([_r("R20", "/D4", net)]
                                            if "CABLED" in net else []))
        assert leds == {} and len(w) == 1, net
def test_native_usb_through_jlc_c_receptacle_pin_names(tmp_path):
    """A JLC/EasyEDA USB-C symbol (TYPE-C-31-M-12) names its rows DP1/DP2
    and DN1/DN2; the MCU reaches them through 22R series resistors and has
    a console."""
    mcu = ("U1", "ESP32-S3-WROOM-1", "Module",
           {**MCU_PINS, "11": ("/MCU_DM", "IO19"),
            "12": ("/MCU_DP", "IO20")})
    usb = ("J1", "TYPE-C-31-M-12", "USB_C",
           {"A6": ("/USB_DP", "DP1"), "B6": ("/USB_DP", "DP2"),
            "A7": ("/USB_DM", "DN1"), "B7": ("/USB_DM", "DN2"),
            "A1": ("GND", "GND")})
    rp = ("R8", "22", "R_0603", {"1": ("/USB_DP", ""), "2": ("/MCU_DP", "")})
    rm = ("R9", "22", "R_0603", {"1": ("/USB_DM", ""), "2": ("/MCU_DM", "")})
    base = [b for b in BOARD if b[0] not in ("U1", "U4")]
    _, rep = run_obs(tmp_path, base + [mcu, usb, rp, rm])
    assert rep["console"]["native_usb"] == ["U1"]
    assert "no_console" not in {v["check"] for v in rep["violations"]}


def test_monitor_ic_counts(tmp_path):
    board = BOARD + [("U5", "INA186A1", "SOT-23-6", {
        "1": ("+12V", "IN+"), "2": ("/AMP12", "IN-"), "3": ("+3V3", "VS"),
        "4": ("GND", "GND")})]
    _, rep = run_obs(tmp_path, board)
    r12 = next(r for r in rep["rails"] if r["net"] == "+12V")
    assert r12["status"] == "self" and r12["paths"][0]["pin"] == "U5.1(IN+)"


# ---------------------------------------------------------------- first_spin

POWER = {"domain": "power",
         "findings": [
             {"id": "POWER-1", "board": "core", "severity": "blocker",
              "finding": "5 A in 0.255 mm tracks", "fix": "patches + vias",
              "fault_class": "PI-08"},
             {"id": "POWER-2", "board": "core", "severity": "major",
              "finding": "inrush past SOA", "fault_class": "RATE-19"},
             {"id": "POWER-3", "board": "core", "severity": "minor",
              "finding": "TVS clamp | above abs-max"}],
         "known_unknowns": [
             {"fact": "CH224 abs max 32 V", "status": "verified",
              "could_stop_board": True},
             {"fact": "CH224 VBUS pin tolerant to 32 V", "status": "unverified",
              "could_stop_board": True},
             {"fact": "fallback PDO", "status": "unverified",
              "could_stop_board": False}],
         "tools_wanted": [{"tool": "soa_check", "checks": "Vds*Id vs SOA"}]}
THERMAL = {"domain": "thermal",
           "findings": [{"id": "THERMAL-1", "board": "core",
                         "severity": "blocker", "finding": "pad-up, no heatsink",
                         "fault_class": "THERM-02"}],
           "known_unknowns": [{"fact": "theta 8 C/W", "status": "wrong",
                               "could_stop_board": True}],
           "tools_wanted": [{"tool": "soa_check", "checks": "same"},
                            {"tool": "top-slug mode", "checks": "heatsink path"}]}


def review_dir(tmp_path, disp=None, res=None) -> Path:
    d = tmp_path / "ws" / "reports" / "first-spin"
    d.mkdir(parents=True)
    (d / "power.json").write_text(json.dumps(POWER), encoding="utf-8")
    (d / "thermal.json").write_text(json.dumps(THERMAL), encoding="utf-8")
    (d / "eth_clk.report.json").write_text("{}", encoding="utf-8")  # not a review
    if disp is not None:
        (d / "dispositions.json").write_text(json.dumps(disp), encoding="utf-8")
    if res is not None:
        (d / "resolutions.json").write_text(json.dumps(res), encoding="utf-8")
    return d


def fs(tmp_path, *extra):
    out = tmp_path / "fs.json"
    code = first_spin.main(["--workspace", str(tmp_path / "ws"), "--out",
                            str(out), *extra])
    return code, json.loads(out.read_text(encoding="utf-8"))


def test_first_spin_open_items(tmp_path):
    review_dir(tmp_path, disp={"POWER-1": ["fixed", "8 vias, 9.6 A vs 5 A"],
                               "POWER-2": {"disposition": "fixed", "how": ""},
                               "GONE-1": ["fixed", "x"]})
    code, rep = fs(tmp_path)
    assert code == 1 and rep["status"] == "open"
    got = [(o["kind"], o["id"]) for o in rep["open"]]
    assert ("undisposed", "THERMAL-1") in got
    assert ("no_how", "POWER-2") in got
    assert ("unknown_open", "power:1") in got
    assert ("unknown_open", "thermal:0") in got
    assert ("dangling", "GONE-1") in got
    assert all(o["id"] != "POWER-3" for o in rep["open"])   # minor may wait
    assert got[0] == ("undisposed", "THERMAL-1")             # worst first
    assert rep["counts"]["power"] == {"blocker": 1, "major": 1, "minor": 1,
                                      "note": 0}
    tools = {t["tool"]: t["domains"] for t in rep["tools_wanted"]}
    assert tools == {"soa_check": ["power", "thermal"],
                     "top-slug mode": ["thermal"]}


def test_first_spin_all_answered_writes_the_table(tmp_path):
    review_dir(tmp_path,
               disp={"POWER-1": ["fixed", "8 vias"],
                     "POWER-2": ["contingency", "DNP C; bring-up reads inrush"],
                     "THERMAL-1": ["fixed", "lid heatsink, Tj 101-108 C"]},
               res={"power:1": {"status": "verified", "how": "V2.0 t.8.1.1"},
                    "thermal:0": {"status": "resolved", "how": "datasheet 44.8"}})
    md = tmp_path / "d.md"
    code, rep = fs(tmp_path, "--md", str(md))
    assert code == 0 and rep["open"] == [], rep["open"]
    text = md.read_text(encoding="utf-8")
    assert "| POWER-1 | core | blocker |" in text
    assert "TVS clamp / above abs-max" in text      # pipes escaped
    assert "## Tools wanted" in text


def test_tools_wanted_as_bare_strings(tmp_path):
    """A reviewer who lists tools_wanted as one-line strings (Hive Pulse's
    board review did) must not crash the report: the string is the tool."""
    d = review_dir(tmp_path, disp={"POWER-1": ["fixed", "8 vias"],
                                   "POWER-2": ["fixed", "x"],
                                   "THERMAL-1": ["fixed", "lid"]})
    rev = dict(POWER, domain="board",
               findings=[], known_unknowns=[],
               tools_wanted=["pad-pairing check from the datasheet",
                             {"tool": "soa_check", "checks": "x"}, 7])
    (d / "board.json").write_text(json.dumps(rev), encoding="utf-8")
    md = tmp_path / "d.md"
    code, rep = fs(tmp_path, "--md", str(md))
    assert rep["status"] != "error", rep
    tools = {t["tool"]: t["domains"] for t in rep["tools_wanted"]}
    assert tools["pad-pairing check from the datasheet"] == ["board"]
    assert sorted(tools["soa_check"]) == ["board", "power", "thermal"]
    assert "pad-pairing check" in md.read_text(encoding="utf-8")


def test_first_spin_bad_disposition_and_errors(tmp_path):
    review_dir(tmp_path, disp={"POWER-1": ["ignored", "meh"]})
    code, rep = fs(tmp_path)
    assert ("bad_disposition", "POWER-1") in [(o["kind"], o["id"])
                                              for o in rep["open"]]
    assert first_spin.main(["--dir", str(tmp_path / "nope")]) == 2


def test_a_workspace_with_no_review_yet_has_nothing_to_judge(tmp_path):
    """A board before its first-spin review (no reports/first-spin, or an
    empty one) has nothing to answer: exit 0 and say why, not exit 2."""
    (tmp_path / "ws").mkdir()
    code, rep = fs(tmp_path)
    assert code == 0 and rep["status"] == "pass"
    assert "no first-spin review yet" in rep["nothing_to_judge"]
    assert rep["open"] == [] and rep["domains"] == []
    d = tmp_path / "ws" / "reports" / "first-spin"
    d.mkdir(parents=True)
    (d / "eth_clk.report.json").write_text("{}", encoding="utf-8")  # not a review
    code, rep = fs(tmp_path)
    assert code == 0 and "no first-spin review yet" in rep["nothing_to_judge"]


def test_no_review_yet_still_classes_the_reviewers_files(tmp_path):
    """With no domain review, the schematic/board reviewers' files are still
    classed, and an unclassed blocker in them is still open."""
    rp = tmp_path / "ws" / "reports"
    rp.mkdir(parents=True)
    (rp / "review-board.json").write_text(json.dumps({"violations": [
        {"check": "board-review", "severity": "error", "msg": "no keep-out"}]}),
        encoding="utf-8")
    code, rep = fs(tmp_path)
    assert code == 1
    assert [(o["kind"], o["id"]) for o in rep["open"]] == [
        ("unclassed", "review-board:0")]
    assert "nothing_to_judge" not in rep
    assert "no first-spin review yet" in rep["not_judged"][0]


def test_a_wrong_path_is_still_an_error(tmp_path):
    (tmp_path / "empty").mkdir()
    assert first_spin.main(["--dir", str(tmp_path / "empty")]) == 2
    assert first_spin.main(["--workspace", str(tmp_path / "no-such-ws")]) == 2


# ------------------------------------------------------- fault classes -> checks

MODES = """modes:
- id: PI-08
  mode: Pour neck or too few vias at layer transition
  coverage: {script: check_current, rule: '-', level: L2}
- id: RATE-19
  mode: Inrush or hot-plug current
  coverage: {script: '-', rule: '-', level: L0}
- id: FAB-02
  mode: Annular ring too small
  coverage: {script: dfm_check, rule: '-', level: L2}
- id: THERM-02
  mode: Tj above abs max from optimistic theta
  coverage: {script: no_such_check, rule: '-', level: L2}
"""


def classes_of(rep) -> dict:
    return {g["class"] or "new:" + g["mode"]: g for g in rep["classes"]}


def test_every_class_judged_against_the_registry(tmp_path):
    d = review_dir(tmp_path)
    extra = {"domain": "dfm", "findings": [
        {"id": "DFM-6", "board": "core", "severity": "major",
         "finding": "annulus 0.125", "fault_class": "FAB-02",
         "caught_by": "dfm_check"},
        {"id": "AUDIO-1", "board": "core", "severity": "major",
         "finding": "op-amp CM past V+ - 2 V", "fault_class": "new",
         "class_mode": "Op-amp common-mode past its limit"},
        {"id": "DFM-9", "board": "core", "severity": "minor",
         "finding": "paste on vias", "fault_class": "new",
         "class_mode": "Paste over vias"}]}
    (d / "dfm.json").write_text(json.dumps(extra), encoding="utf-8")
    (tmp_path / "modes.yaml").write_text(MODES, encoding="utf-8")
    briefs = tmp_path / "briefs.json"
    code, rep = fs(tmp_path, "--modes", str(tmp_path / "modes.yaml"),
                   "--briefs", str(briefs))
    c = classes_of(rep)
    assert c["PI-08"]["verdict"] == "check_blind"
    assert c["PI-08"]["check"] == "check_current"
    assert c["RATE-19"]["verdict"] == "no_check"
    assert c["FAB-02"]["verdict"] == "caught"
    # a registry check that isn't in scripts/ is no check
    assert c["THERM-02"]["verdict"] == "no_check"
    assert c["new:Op-amp common-mode past its limit"]["verdict"] == "new_class"
    assert c["new:Paste over vias"]["worst"] == "minor"
    got = json.loads(briefs.read_text(encoding="utf-8"))
    assert got == rep["briefs"]
    titles = [b["title"] for b in got]
    # one per class with a blocker or major the checks didn't catch
    assert len(titles) == 4, titles
    assert titles[0].startswith("check_current misses Pour neck")
    assert any(t == "hwde catches Op-amp common-mode past its limit"
               for t in titles)
    assert not any("Paste" in t or "Annular" in t for t in titles)
    _, low = fs(tmp_path, "--modes", str(tmp_path / "modes.yaml"),
                "--brief-severity", "minor")
    assert len(low["briefs"]) == 5            # the minor new class too
    assert any("Paste over vias" in b["title"] for b in low["briefs"])
    b = next(b for b in got if b["class"] == "PI-08")
    assert "POWER-1" in b["done"] and "5 A in 0.255 mm tracks" in b["known"]


def test_an_unclassed_blocker_is_open(tmp_path):
    d = review_dir(tmp_path,
                   disp={"POWER-1": ["fixed", "8 vias"],
                         "POWER-2": ["fixed", "470k"],
                         "THERMAL-1": ["fixed", "heatsink"]},
                   res={"power:1": {"status": "verified", "how": "t.8.1.1"},
                        "thermal:0": {"status": "resolved", "how": "44.8"}})
    rev = json.loads((d / "thermal.json").read_text(encoding="utf-8"))
    del rev["findings"][0]["fault_class"]
    (d / "thermal.json").write_text(json.dumps(rev), encoding="utf-8")
    code, rep = fs(tmp_path)
    assert code == 1
    assert [(o["kind"], o["id"]) for o in rep["open"]] == [
        ("unclassed", "THERMAL-1")]


def test_the_reviewers_files_join_the_classes(tmp_path):
    review_dir(tmp_path)
    rp = tmp_path / "ws" / "reports"
    (rp / "review-board.json").write_text(json.dumps({"violations": [
        {"check": "board-review", "severity": "error", "msg": "copper under "
         "the antenna", "kind": "antenna", "fault_class": "PI-08"},
        {"check": "board-review", "severity": "warning", "msg": "a jog"}]}),
        encoding="utf-8")
    (tmp_path / "modes.yaml").write_text(MODES, encoding="utf-8")
    code, rep = fs(tmp_path, "--modes", str(tmp_path / "modes.yaml"))
    ids = [x["id"] for x in classes_of(rep)["PI-08"]["findings"]]
    assert ids == ["POWER-1", "review-board:0"]
    # an unclassed reviewer warning is not open: only blockers and majors are
    assert all(o["id"] != "review-board:1" for o in rep["open"])


HIFI = REPO / "tests" / "fixtures" / "first-spin"


def test_hifi_review_2_classed():
    """hifi-receiver-2's first-spin review (task 261029-020622), its 27
    blockers and majors classed, judged against the registry as it stood
    when they were classed."""
    rep = first_spin.run(type("A", (), {
        "dir": str(HIFI / "hifi-review-2"), "workspace": None, "md": None,
        "briefs": None, "modes": str(HIFI / "hifi-review-2.modes.yaml")})())
    v = {g["class"]: g["verdict"] for g in rep["classes"]}
    assert sum(len(g["findings"]) for g in rep["classes"]) == 27
    assert v["PI-08"] == "check_blind"     # POWER-1: check_current, 5 A path
    assert v["EMC-13"] == "check_blind"    # DIGITAL-19: antenna keep-out
    assert v["MECH-13"] == "check_blind"   # DFM-1/12, PARTS-7: post holes
    assert v["FW-01"] == "no_check"        # DIGITAL-1: oscillator on GPIO0
    assert v["FAB-02"] == "caught"         # DFM-6: the dfm gate had it
    assert sorted(set(v.values())) == ["caught", "check_blind", "no_check"]
    assert len(rep["briefs"]) == 18


def test_hifi_classes_are_in_the_registry():
    modes = first_spin.load_modes(REPO / "docs" / "failure-modes.yaml")
    pinned = first_spin.load_modes(HIFI / "hifi-review-2.modes.yaml")
    assert set(pinned) <= set(modes)
