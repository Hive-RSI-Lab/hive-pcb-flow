"""eng may not import scripts/, so the ripple rule's inductances are held to
the board checks' own here."""
import check_decoupling
import pdnlib

from eng.sim import ripple_l


def test_the_rule_uses_the_board_checks_figures():
    assert ripple_l.BODY_NH == {**pdnlib.ESL_BODY_NH, "can": pdnlib.ESL_BULK_NH}
    assert ripple_l.VIA_NH == check_decoupling.NH_PER_VIA
