"""eng may not import scripts/, so the ESD loop rule's track and via
inductances are held to the board check's own here."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "scripts"), str(REPO / "scripts/lib")]
import check_esd  # noqa: E402

from eng.sim import esd_loop  # noqa: E402


def test_the_rule_uses_the_board_checks_figures():
    assert esd_loop.NH_PER_MM == check_esd.NH_PER_MM
    assert esd_loop.NH_PER_VIA == check_esd.NH_PER_VIA
