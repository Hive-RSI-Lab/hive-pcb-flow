"""eng.contracts on graphs that are not circuits (a hydraulic pilot line,
a deployment) and on the small circuit cases its rules were written for."""
from eng import contracts as ec
from eng.contracts import Contract, Element, Graph, Node, Rule, Terminal


def _g(nodes, terms, elems=()):
    return Graph({n.name: n for n in nodes}, list(terms), list(elems))


# --- hydraulics: a pilot-operated valve's pilot port needs a defined
# pressure; a check valve from the pump line straight to tank is a short.

PILOT = Contract("pilot", lambda t: t.name == "X", [Rule("connected"),
                 Rule("defined")], why="a floating pilot lets the spool drift",
                 source="valve catalogue, pilot connection")


def test_hydraulic_pilot_floating_is_found():
    g = _g([Node("P", "supply", 200.0), Node("T", "ground", 0.0),
            Node("pilot")],
           [Terminal("V1", "X", "pilot", "in"),
            Terminal("V2", "X", "pilot", "in")])
    fs = ec.check(g, [PILOT])
    assert {f["owner"] for f in fs} == {"V1", "V2"}
    assert all(f["rule"] == "defined" and f["why"] for f in fs)


def test_hydraulic_pilot_through_orifice_is_defined():
    g = _g([Node("P", "supply", 200.0), Node("T", "ground", 0.0),
            Node("pilot")],
           [Terminal("V1", "X", "pilot", "in")],
           [Element("OR1", "orifice", "pilot", "P", 0.8)])
    assert ec.check(g, [PILOT]) == []


def test_hydraulic_pilot_unconnected():
    g = _g([Node("P", "supply", 200.0)], [Terminal("V1", "X", None, "in")])
    fs = ec.check(g, [PILOT])
    assert [f["rule"] for f in fs] == ["connected"]


def test_check_valve_pump_to_tank_is_a_forward_path():
    g = _g([Node("P", "supply", 200.0), Node("T", "ground", 0.0)], [],
           [Element("CV1", "check", "P", "T", oneway=True),
            Element("CV2", "check", "T", "P", oneway=True)])
    fs = ec.forward_paths(g)
    assert [f["owner"] for f in fs] == ["CV1"]


# --- deployment: two services both bind one port; contention needs no
# contract, only the graph.

def test_two_outputs_on_one_node_contend():
    g = _g([Node("port8080")],
           [Terminal("web", "listen", "port8080", "out"),
            Terminal("admin", "listen", "port8080", "out"),
            Terminal("lb", "upstream", "port8080", "in")])
    fs = ec.contention(g)
    assert len(fs) == 1 and fs[0]["owners"] == ["admin", "web"]


def test_one_owner_two_outputs_is_not_contention():
    g = _g([Node("n")], [Terminal("U1", "A", "n", "out"),
                         Terminal("U1", "B", "n", "out")])
    assert ec.contention(g) == []


# --- circuits: the cases the rules were written for.

RESET = Contract("reset_low", lambda t: t.name == "nRST",
                 [Rule("defined"), Rule("level", want="high", ports=True)])


def _rst(pull_to, extra=()):
    nodes = [Node("3V3", "supply", 3.3), Node("GND", "ground", 0.0),
             Node("rst")]
    terms = [Terminal("U1", "nRST", "rst", "in"), *extra]
    elems = [Element("R1", "R", "rst", pull_to, 10e3),
             Element("C1", "C", "rst", "GND", 100e-9)]
    return _g(nodes, terms, elems)


def test_reset_pulled_high_passes():
    assert ec.check(_rst("3V3"), [RESET]) == []


def test_reset_pulled_low_is_held_in_reset():
    fs = ec.check(_rst("GND"), [RESET])
    assert [f["rule"] for f in fs] == ["level"]
    assert "pulled low" in fs[0]["msg"]


def test_reset_pulled_low_but_a_port_may_drive_it():
    port = Terminal("J1", "1", "rst", "port")
    assert ec.check(_rst("GND", [port]), [RESET]) == []


def test_capacitor_alone_does_not_define_a_level():
    g = _g([Node("GND", "ground", 0.0), Node("rst")],
           [Terminal("U1", "nRST", "rst", "in")],
           [Element("C1", "C", "rst", "GND", 1e-7)])
    assert [f["rule"] for f in ec.check(g, [RESET])] == ["defined"]


def test_reach_through_series_resistor_sees_a_driver():
    g = _g([Node("a"), Node("b")],
           [Terminal("U1", "IN", "a", "in"), Terminal("U2", "OUT", "b", "out")],
           [Element("R1", "R", "a", "b", 33.0)])
    r = ec.reach(g, "a", owner="U1")
    assert r.driven and not r.sides
    assert ec.static_level(g, "a", "U1") is None


def test_divider_has_no_static_level():
    g = _g([Node("V", "supply", 5.0), Node("G", "ground", 0.0), Node("m")],
           [], [Element("R1", "R", "V", "m", 1e3),
                Element("R2", "R", "m", "G", 1e3)])
    assert ec.reach(g, "m").sides == {"high", "low"}
    assert ec.static_level(g, "m") is None


def test_momentary_switch_is_not_a_pull():
    g = _g([Node("G", "ground", 0.0), Node("btn")],
           [Terminal("U1", "BOOT", "btn", "in")],
           [Element("SW1", "switch", "btn", "G", momentary=True)])
    assert ec.static_level(g, "btn", "U1") is None


def test_element_rule_value_window_and_target():
    c = Contract("fb", lambda t: t.name == "COMP",
                 [Rule("element", kind="C", to="ground", lo=1e-9, hi=1e-7),
                  Rule("not_tied", to="supply")])
    ok = _g([Node("G", "ground", 0.0), Node("comp")],
            [Terminal("U1", "COMP", "comp", "out")],
            [Element("C1", "C", "comp", "G", 10e-9)])
    assert ec.check(ok, [c]) == []
    bad = _g([Node("G", "ground", 0.0), Node("comp")],
             [Terminal("U1", "COMP", "comp", "out")],
             [Element("C1", "C", "comp", "G", 1e-6)])
    assert [f["rule"] for f in ec.check(bad, [c])] == ["element"]
    tied = _g([Node("V", "supply", 3.3)],
              [Terminal("U1", "COMP", "V", "out"),
               Terminal("U2", "VDD", "V", "power")])
    assert {f["rule"] for f in ec.check(tied, [c])} == {"element", "not_tied"}


def test_element_to_own_terminal():
    # a bootstrap cap from BST to the same part's SW pin
    c = Contract("bst", lambda t: t.name == "BST",
                 [Rule("element", kind="C", to="terminal:SW")])
    g = _g([Node("bst"), Node("sw")],
           [Terminal("U1", "BST", "bst", "in"), Terminal("U1", "SW", "sw", "out")],
           [Element("C1", "C", "bst", "sw", 100e-9)])
    assert ec.check(g, [c]) == []
    g2 = _g([Node("bst"), Node("sw"), Node("G", "ground", 0.0)],
            [Terminal("U1", "BST", "bst", "in"), Terminal("U1", "SW", "sw", "out")],
            [Element("C1", "C", "bst", "G", 100e-9)])
    assert len(ec.check(g2, [c])) == 1


def test_first_matching_contract_wins():
    a = Contract("a", lambda t: True, [Rule("connected")])
    b = Contract("b", lambda t: True, [Rule("defined")])
    g = _g([Node("n")], [Terminal("U1", "P", "n", "in"),
                         Terminal("U2", "Q", "n", "in")])
    assert ec.check(g, [a, b]) == []


def test_diode_or_feed_means_no_static_level():
    # an enable pulled low, raised through a diode from any of two sources
    en = Contract("en", lambda t: t.name == "EN",
                  [Rule("level", want="high", ports=True)])
    g = _g([Node("G", "ground", 0.0), Node("en"), Node("a"), Node("b")],
           [Terminal("U1", "EN", "en", "in")],
           [Element("R1", "R", "en", "G", 1e5),
            Element("D1", "D", "a", "en", oneway=True),
            Element("D2", "D", "b", "en", oneway=True)])
    assert ec.reach(g, "en", "U1").fed
    assert ec.check(g, [en]) == []


def test_diode_from_supply_pulls_high():
    g = _g([Node("V", "supply", 5.0), Node("n")],
           [Terminal("U1", "IN", "n", "in")],
           [Element("D1", "D", "V", "n", oneway=True)])
    assert ec.static_level(g, "n", "U1") == "high"


def test_not_tied_flags_only_the_named_target():
    c = Contract("sense", lambda t: t.name == "S",
                 [Rule("not_tied", to="ground")], why="a sense input on "
                 "the reference reads nothing", source="test")
    on_ref = _g([Node("T", "ground", 0.0)], [Terminal("P1", "S", "T", "in"),
                                             Terminal("P2", "R", "T", "in")])
    on_sig = _g([Node("x")], [Terminal("P1", "S", "x", "in"),
                              Terminal("P2", "Q", "x", "out")])
    assert [f["rule"] for f in ec.check(on_ref, [c])] == ["not_tied"]
    assert ec.check(on_sig, [c]) == []


def test_oneway_the_right_way_round_passes():
    g = _g([Node("P", "supply", 5.0), Node("T", "ground", 0.0)], [],
           [Element("D1", "D", "T", "P", oneway=True)])
    assert ec.forward_paths(g) == []


def test_oneway_on_a_negative_source():
    # ground -> negative rail conducts; negative rail -> ground blocks
    g = _g([Node("N", "supply", -5.0), Node("T", "ground", 0.0)], [],
           [Element("D1", "D", "T", "N", oneway=True),
            Element("D2", "D", "N", "T", oneway=True)])
    assert [f["owner"] for f in ec.forward_paths(g)] == ["D1"]
