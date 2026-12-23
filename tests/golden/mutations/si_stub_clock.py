"""Mutant: si-stub-clock (usbbuck4).

MCO's pad-to-pad run keeps its shape, split at (140.4, 130), where a 68 mm
B.Cu spur leaves it and ends in open copper, as a load that was removed
leaves it. (The split matters: KiCad joins track ends, not an end to another
track's body.)
That is past t_rise / 6 of the net's edge (~55 mm on this stackup), so the
edge comes back off the open end into the receiver. DRC sees a dangling track
at most. Must be caught by check_si (si_stub_long on /MCO).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib

RUN = [(140.4, 123.0), (140.4, 130.0), (140.4, 138.6)]
PTS = [(140.4, 130.0), (157.0, 130.0), (157.0, 138.6), (150.0, 138.6),
       (150.0, 124.0), (144.0, 124.0), (144.0, 128.0), (147.0, 128.0),
       (147.0, 136.0)]


def surgery(text):
    text = mutlib.remove_block(
        text, "(start 140.4 123)\n\t\t(end 140.4 138.6)", "(segment",
        "split MCO B.Cu run")
    legs = [*zip(RUN, RUN[1:]), *zip(PTS, PTS[1:])]
    items = "".join(
        mutlib.segment_sexpr(a, b, 0.25, "B.Cu", "/MCO",
                             f"aaaa1632-dead-beef-0032-0000000000{i:02d}")
        for i, (a, b) in enumerate(legs, 1))
    text = mutlib.append_items(text, items, "MCO spur")
    mm = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(PTS, PTS[1:]))
    return text, {"target_net": "/MCO", "stub_mm": round(mm, 1)}


if __name__ == "__main__":
    sys.exit(mutlib.run("si-stub-clock", "usbbuck4", surgery))
