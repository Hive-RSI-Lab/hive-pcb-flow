"""Mutant: old-revision-printed (blinky2).

FAB fault: the board prints "blinky2 REV 3", and its title block says revision
4. KiCad's DRC passes it. Must be caught by dfm_check (kind
"printed_revision_differs"). Quiet twin: "REV 4" (tests/test_dfm_board_notes.py).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mutlib


def surgery(text, rev="3", title="4"):
    text = mutlib.replace_once(text, '\t(paper "A4")\n', '\t(paper "A4")\n'
                               f'\t(title_block\n\t\t(rev "{title}")\n\t)\n',
                               "the title block")
    return mutlib.replace_once(text, '(gr_text "blinky2"',
                               f'(gr_text "blinky2 REV {rev}"', "the print"), {
        "rev": rev, "title": title}


if __name__ == "__main__":
    sys.exit(mutlib.run("old-revision-printed", "blinky2", surgery))
