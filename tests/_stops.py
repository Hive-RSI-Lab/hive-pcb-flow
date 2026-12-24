"""A picture packet for a test workspace, without drawing: the snapshot is the
real one, the picture is a stand-in file."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import geom
import stoplib


def show_board(ws: Path, board: str, cp: str, verdict: str | None = None,
               made: str = "2026-12-21T12:00:00+00:00") -> str:
    """Returns the picture set's number, for `human --shown`. `verdict` is what
    place_judge.py is made to have said, for stop 3."""
    d = stoplib.stop_dir(ws, cp)
    d.mkdir(parents=True, exist_ok=True)
    pic = d / "front.png"
    pic.write_bytes(b"stand-in picture")
    pcb = stoplib.board_path(ws, {"board": board})
    snap = stoplib.snapshot(geom.BoardGeom.from_file(pcb), cp)
    number = stoplib.set_id(snap, cp)
    judge = {"judge": {
        "verdict": verdict, "scores": {"legal": "pass", "heat": verdict},
        "conditions": [],
        "inputs": stoplib.input_hashes(stoplib.judge_inputs(ws, pcb))}}
    (d / "packet.json").write_text(json.dumps({
        "checkpoint": cp, "id": number, "made": made,
        **(judge if verdict else {}),
        "snapshot": snap,
        "pictures": [{"path": pic.relative_to(ws).as_posix(),
                      "sha256": hashlib.sha256(pic.read_bytes()).hexdigest()}],
    }), encoding="utf-8")
    return number
