## 2026-12-22 [dfm][rf] The coil was copper no net owned
Found working #1645, 2026-12-22. The review of the 20 m amplifier (FAB-22)
found a printed spiral drawn as plain copper in its footprint, with no net and
no net_tie_pad_groups. KiCad 10.0.6 treats such copper three ways. Joining two
nets, it is a short at each pad. On one net's pad it is a clearance error
against the pad it belongs to. Touching no pad it is nothing at all: DRC is
silent. No message says the footprint is the fault, and writing a net on the
drawing changes nothing. With net_tie_pad_groups DRC goes quiet, and then the
spacing between the turns is measured by nobody, because DRC and the gerber
clearance check only compare separate pieces of copper.

check_net_tie now names both. etched_copper_no_net is an error where the copper
joins two nets undeclared, and a warning where it sits on one net or floats.
net_tie_gap is an error for a slot inside one piece of a net tie narrower than
the fab's clearance for that layer count and copper weight.

The proposal asked for an error on all copper with no net. On 67 saved boards
the only hit was a harmless strip under a WSON-8, so that case warns. KiCad's
own net-tie footprints pass; an SMA edge connector and a printed antenna from
its library warn, and both do fail DRC against their own pads when used.

Lesson: draw etched parts as custom pads, or declare the tie. A part DRC has
been told to leave alone needs its own check of the spacing inside it.

Triage: now L2 | target L2 | owner scripts/check_net_tie.py | status done | note tests/test_check_net_tie.py (mutants etched-copper-no-net and net-tie-gap fail, the stock net-tie footprints pass)
