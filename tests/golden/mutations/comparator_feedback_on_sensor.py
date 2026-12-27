"""Mutant comparator-feedback-on-sensor - netlist fault, no copper.

An over-temperature comparator with an open-drain output. Its feedback
resistor lands on the thermistor's own net, which is also the comparator's +
input, so the temperature reading steps each time the output switches.
netlist_audit must raise comparator_feedback_on_sensor; the quiet twin has
10k between the thermistor and the input, with the feedback on the input's
side (tests/test_comparator_feedback.py). PCB-0005-A was wired like the fault
until its schematic review."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib  # noqa: E402
from _sigfault import build, node  # noqa: E402


def netlist(fault=True):
    plus, fb = node("U91", "3", "+", "input"), node("R92", "1", "")
    sensor = [node("RT91", "1", ""), node("R91", "1", "")]
    comps = {"U91": "LMV331", "RT91": "10k B3950 NTC", "R91": "10k",
             "R92": "56k", "R93": "10k", "R94": "10k", "R95": "1k"}
    nets = {"/T_REF": [node("U91", "1", "-", "input"), node("R94", "1", ""),
                       node("R95", "1", "")],
            "/OVERTEMP": [node("U91", "4", "", "open_collector"),
                          node("R92", "2", ""), node("R93", "1", "")]}
    if fault:
        nets["/NTC"] = [*sensor, plus, fb]
    else:
        comps["R96"] = "10k"
        nets["/NTC"] = [*sensor, node("R96", "1", "")]
        nets["/NTC_CMP"] = [node("R96", "2", ""), plus, fb]
    return build(
        comps,
        {"+3V3": [node("U91", "5", "V+", "power_in"), node("R91", "2", ""),
                  node("R93", "2", ""), node("R94", "2", "")],
         "GND": [node("U91", "2", "V-", "power_in"), node("RT91", "2", ""),
                 node("R95", "2", "")]}, nets)


def surgery(text):
    return text, {
        "ref": "U91",
        "fault": "the feedback resistor lands on the thermistor's net",
        "sidecars": {"usbbuck4.net": netlist()},
    }


if __name__ == "__main__":
    sys.exit(mutlib.run("comparator-feedback-on-sensor", "usbbuck4", surgery))
