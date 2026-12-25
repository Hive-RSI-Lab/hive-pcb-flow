"""Mutant usb-cc-one-resistor - netlist fault, no copper.

A second USB-C sink port has its two CC pins on one net with one 5.1 k, the
first Raspberry Pi 4's defect. The resistor is the right value on each pin
read alone. check_usb_phy must raise usb_cc_tied; the quiet twin gives each
pin its own net and resistor (tests/test_check_usb_phy.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    cc1 = [node("J91", "A5", "CC1", "bidirectional"), node("R91", "1", "")]
    cc2 = [node("J91", "B5", "CC2", "bidirectional")]
    parts = {"J91": "USB_C_Receptacle_USB2.0_16P", "R91": "5.1k"}
    gnd = [node("J91", "A1", "GND"), node("R91", "2", "")]
    if fault:
        nets = {"/AUX_CC": cc1 + cc2}
    else:
        parts["R92"] = "5.1k"
        gnd.append(node("R92", "2", ""))
        nets = {"/AUX_CC1": cc1, "/AUX_CC2": cc2 + [node("R92", "1", "")]}
    nets["/VBUS_AUX"] = [node("J91", "A4", "VBUS"), node("J91", "B9", "VBUS")]
    return build(parts, {"GND": gnd}, nets)


def surgery(text):
    return text, {
        "ref": "J91",
        "fault": "CC1 and CC2 of a USB-C sink share one 5.1 k",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("usb-cc-one-resistor", "usbbuck4", surgery))
