"""eng may not import scripts/, so the ripple rule's inductances are held to
the board checks' own here."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "scripts"), str(REPO / "scripts/lib")]
import check_decoupling  # noqa: E402
import pdnlib  # noqa: E402

from eng.sim import ripple_l  # noqa: E402


def test_the_rule_uses_the_board_checks_figures():
    assert ripple_l.BODY_NH == {**pdnlib.ESL_BODY_NH, "can": pdnlib.ESL_BULK_NH}
    assert ripple_l.VIA_NH == check_decoupling.NH_PER_VIA
