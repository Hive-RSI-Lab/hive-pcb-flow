"""Mutant: fw-spotify-wroom-n4 (usbbuck4).

REQUIREMENTS fault (the hit: the HeyPCB amp board, hive-pcb-flow #1569,
where the brief asked for Spotify Connect and the board carried an ESP32
module with no PSRAM, and no fw target existed to say so). usbbuck4's own
netlist gains an ESP32-WROOM-32E-N4, U9, on +3V3 and GND, and a
requirements.md beside the board asks for Spotify Connect. cspot, the open
firmware for it, will not run on a WROOM with no PSRAM. ERC and DRC see a
module on its rails. The board's copper is untouched (check_fw reads the
netlist and requirements.md beside it). Must be caught by check_fw (kind
"fw_module_need", ref U9).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

NETLIST = mutlib.GOLDEN / "netlist" / "usbbuck4.net"

COMPS = '\t\t(comp (ref "U9") (value "ESP32-WROOM-32E-N4"))\n'

REQUIREMENTS = """# Requirements

- Plays Spotify Connect over Wi-Fi to the amplifier, powered from USB-C.
"""


def _node(ref, pin, fn):
    return (f'(node (ref "{ref}") (pin "{pin}") (pinfunction "{fn}") '
            '(pintype "passive"))')


def _onto(text, net, nodes):
    """nodes added to net `net` (the (nets ...) section only: a component's
    fields carry names too)."""
    comps, sep, nets = text.partition("\t(nets\n")
    head = f'(name "{net}")'
    if not sep or nets.count(head) != 1:
        raise mutlib.SurgeryError(f"net {net} not found once in {NETLIST.name}")
    return comps + sep + nets.replace(head, head + " " + " ".join(nodes), 1)


def netlist():
    text = NETLIST.read_text(encoding="utf-8")
    text = mutlib.replace_once(text, "\t(components\n",
                               "\t(components\n" + COMPS, "components")
    text = _onto(text, "+3V3", [_node("U9", "2", "3V3")])
    text = _onto(text, "GND", [_node("U9", "1", "GND")])
    return text


def surgery(text):
    return text, {"ref": "U9", "fault": "ESP32-WROOM-32E-N4 (no PSRAM) for Spotify Connect",
                  "sidecars": {"usbbuck4.net": netlist(),
                               "requirements.md": REQUIREMENTS}}


if __name__ == "__main__":
    sys.exit(mutlib.run("fw-spotify-wroom-n4", "usbbuck4", surgery))
