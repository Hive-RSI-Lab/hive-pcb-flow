"""Is any IC's control pin (enable, reset, shutdown, mute, select, address,
mode) left unconnected?

A control pin left open reads whatever its internal pull or leakage says.
Some parts pull it to the working level and say so; many don't, and the
part then starts or not by chance, or switches with a finger near it. ERC
lets an open passive pin through and nothing else looks.
"""
import doubtlib
import pin_contracts

QUESTION = ("Is any IC control pin (enable, reset, shutdown, mute, select, "
            "address, mode) left unconnected?")
DOMAIN = "digital"
WHY = "an open enable or reset reads its leakage: the part starts by chance"


def controls(board):
    out = []
    for ref in board.ics():
        for pin, meta in board.pins[ref].items():
            if pin_contracts.is_control(meta["name"], pin):
                out.append((ref, pin, meta))
    return out


def applies(board):
    return bool(controls(board))


def answer(board):
    unknowns, ev, n = [], [], 0
    for ref, pin, meta in controls(board):
        n += 1
        if board.is_unconnected(meta["net"]):
            unknowns.append(
                f"{ref} ({board.mpn(ref)}) pin {pin} {meta['name']} is open: "
                "does the datasheet give it an internal pull to the level "
                "the board needs? (else tie it)")
    ev.append(f"{n} control pin(s) on {len(board.ics())} IC(s); "
              f"{n - len(unknowns)} connected")
    return doubtlib.combine([], unknowns, ev)
