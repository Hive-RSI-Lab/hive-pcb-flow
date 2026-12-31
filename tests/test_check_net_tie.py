"""Net-tie bridges (#1008): KRT's writer moved every net-less copper graphic
to silkscreen, a net-tie footprint's bridge included, and DRC can't see the
pads come apart (each pad keeps its own net; footprint graphics aren't
connectivity). krt_launch now holds net-tie footprints out of that move, and
check_net_tie fails a net-tie group whose pads the footprint's own copper
leaves in more than one piece. It also judges copper a footprint draws with
no net, and slots inside a net tie's copper the fab can close (#1645)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS / "lib"))

import check_net_tie  # noqa: E402
import env  # noqa: E402
import krt_launch  # noqa: E402
from _boards import stock_footprints  # noqa: E402

LAUNCH = SCRIPTS / "lib" / "krt_launch.py"
GOLD = ROOT / "tests" / "golden" / "blinky2" / "blinky2.kicad_pcb"
MUTANTS = ROOT / "tests" / "golden" / "mutants"
MUT = MUTANTS / "net-tie-open" / "blinky2.kicad_pcb"
# the mutant's bridge, on silk (its uuid makes the anchor unique)
MUT_BRIDGE = '(layer "F.SilkS")\n\t\t\t(uuid "4e71e000-0000-4000-8000-000000000004")'

HEAD = ('(kicad_pcb (version 20241229) (generator "pcbnew")\n'
        '  (general (thickness 1.6))\n'
        '  (layers (0 "F.Cu" signal) (4 "In1.Cu" signal) (6 "In2.Cu" signal)'
        ' (2 "B.Cu" signal) (1 "F.Mask" user) (3 "B.Mask" user)'
        ' (5 "F.SilkS" user) (7 "B.SilkS" user) (13 "F.Paste" user)'
        ' (15 "B.Paste" user) (25 "Edge.Cuts" user) (29 "B.CrtYd" user)'
        ' (31 "F.CrtYd" user) (33 "B.Fab" user) (35 "F.Fab" user))\n'
        '  (net 0 "")\n')
# a SolderJumper-3: pads 1 x 1.5 mm at x -1.3, 0, 1.3
PADS = (("1", -1.3, "GND"), ("2", 0, "/BOOT0"), ("3", 1.3, "+3V3"))
# x span of the bridge from pad 1 to pad 2, and from pad 2 to pad 3
SPAN = {"12": (-0.9, -0.4), "23": (0.4, 0.9)}


def poly(tag, x0, x1, layer, uid, y=0.3):
    return (f'({tag} (pts (xy {x0} -{y}) (xy {x1} -{y}) (xy {x1} {y}) '
            f'(xy {x0} {y})) (stroke (width 0) (type solid)) (fill yes) '
            f'(layer "{layer}") (uuid "{uid}"))')


def jumper(ref="JP1", groups=("1, 2",), bridges=None, side="F", at="50 40",
           pads=PADS, width=1, extra=()):
    """A jumper footprint, one item per line. groups: its
    net_tie_pad_groups (None: not a net tie); bridges: {"12" | "23": layer},
    each an fp_poly with uuid "<ref>-<name>" (default: 1-2 on copper)."""
    bridges = {"12": f"{side}.Cu"} if bridges is None else bridges
    lines = [f'  (footprint "Jumper:Test_{ref}" (layer "{side}.Cu") (at {at}) '
             f'(uuid "{ref}-fp")',
             f'    (property "Reference" "{ref}" (at 0 -2 0) '
             f'(layer "{side}.SilkS") (uuid "{ref}-ref"))']
    if groups is not None:
        lines.append("    (net_tie_pad_groups "
                     + " ".join(f'"{g}"' for g in groups) + ")")
    lines += [f"    {poly('fp_poly', *SPAN[k], layer, f'{ref}-{k}')}"
              for k, layer in bridges.items()]
    lines += [f"    {e}" for e in extra]
    lines += [f'    (pad "{n}" smd rect (at {x} 0) (size {width} 1.5) '
              f'(layers "{side}.Cu" "{side}.Mask") (net "{net}") '
              f'(uuid "{ref}-p{n}"))' for n, x, net in pads]
    return "\n".join(lines) + "\n  )\n"


# a copper logo that is a footprint, and one drawn on the board: both net-less
LOGO = ('  (footprint "Logo:Test_Copper" (layer "F.Cu") (at 70 40) '
        '(uuid "LOGO1-fp")\n'
        '    (property "Reference" "LOGO1" (at 0 -2 0) (layer "F.SilkS") '
        '(uuid "LOGO1-ref"))\n'
        f'    {poly("fp_poly", -1, 1, "F.Cu", "LOGO1-art", y=1)}\n'
        '  )\n')
ART = f'  {poly("gr_poly", 80, 82, "F.Cu", "art", y=1)}\n'


def board(*items):
    return HEAD + "".join(items) + ")\n"


def layer_of(text, uid):
    """The layer of the one-line item whose uuid is `uid`."""
    line = next(ln for ln in text.splitlines() if f'(uuid "{uid}")' in ln)
    return re.search(r'\(layer "([^"]+)"\)', line).group(1)


# KRT's mover, cut down: every one-line fp_poly / gr_poly on copper to silk
FAKE_WRITER = r'''
import re

seen = []


def move_copper_graphics_to_silkscreen(content, *a, **kw):
    seen.append((content, a, kw))
    return re.sub(r'(\((?:fp|gr)_poly .*?\(layer ")([FB])\.Cu"', r'\1\2.SilkS"',
                  content)
'''


def fake_writer():
    mod = types.ModuleType("kicad_writer")
    exec(FAKE_WRITER, mod.__dict__)
    return mod


def _judge(tmp_path, name, *items):
    p = tmp_path / f"{name}.kicad_pcb"
    p.write_text(board(*items), encoding="utf-8")
    return check_net_tie.check(p)


# ------------------------------------------------- krt_launch: the held move

def test_net_tie_footprints_finds_whole_blocks():
    # a string with an unbalanced paren and escaped quotes inside a net tie
    odd = ('(property "Description" "solder (bridged) \\"1(2\\" jumper" '
           '(at 0 0 0) (layer "F.Fab") (uuid "JP1-d"))')
    jp1 = jumper("JP1", extra=[odd])
    jp2 = jumper("JP2", groups=("1, 2", "2, 3"), side="B", at="60 40",
                 bridges={"12": "B.Cu", "23": "B.Cu"})
    text = board(jp1, LOGO, jumper("JP3", groups=None), jp2, ART)
    spans = krt_launch.net_tie_footprints(text)
    assert [text[s:e] for s, e in spans] == [jp1.strip(), jp2.strip()]
    assert krt_launch.net_tie_footprints(board(LOGO, ART)) == []


def test_held_mover_keeps_net_tie_footprints_byte_for_byte():
    mod = fake_writer()
    orig = mod.move_copper_graphics_to_silkscreen
    kept = krt_launch.keep_net_tie_copper(orig)
    assert kept.__wrapped__ is orig
    jp1 = jumper("JP1")
    jp2 = jumper("JP2", groups=("1, 2", "2, 3"), side="B", at="60 40",
                 bridges={"12": "B.Cu", "23": "B.Cu"})
    src = board(jp1, LOGO, jp2, ART)
    out = kept(src, 3, mode="x")
    assert jp1 in out and jp2 in out
    # the logos still move, the footprint's and the board's
    assert layer_of(out, "LOGO1-art") == "F.SilkS"
    assert layer_of(out, "art") == "F.SilkS"
    (seen, a, kw), = mod.seen
    assert "net_tie_pad_groups" not in seen and "LOGO1-art" in seen
    assert a == (3,) and kw == {"mode": "x"}
    # what the mover alone does to the same board (#1008)
    bare = orig(src)
    assert layer_of(bare, "JP1-12") == "F.SilkS"
    assert layer_of(bare, "JP2-23") == "B.SilkS"


def test_held_mover_leaves_a_board_with_nothing_to_hold_to_krt():
    mod = fake_writer()
    src = board(LOGO, ART)
    out = krt_launch.keep_net_tie_copper(mod.move_copper_graphics_to_silkscreen)(src)
    assert mod.seen[0][0] is src
    assert layer_of(out, "LOGO1-art") == "F.SilkS"


def test_held_mover_keeps_a_solder_jumper_bridge_without_net_ties():
    # a normally closed solder jumper (*_Jumper_NC, ulx3s D51/RP3) has no
    # net_tie_pad_groups; its net-less bridge touches its own pads, and
    # moving it to silk opens the jumper
    mod = fake_writer()
    jp = jumper("JP1", groups=None)
    out = krt_launch.keep_net_tie_copper(
        mod.move_copper_graphics_to_silkscreen)(board(jp, LOGO, ART))
    assert jp in out and layer_of(out, "JP1-12") == "F.Cu"
    assert layer_of(out, "LOGO1-art") == "F.SilkS"
    assert layer_of(out, "art") == "F.SilkS"


def test_held_footprints_needs_copper_on_a_pad_of_its_own():
    off = jumper("JP1", groups=None, extra=[
        poly("fp_poly", 4, 5, "F.Cu", "JP1-off")], bridges={})
    on = jumper("JP2", groups=None, at="60 40")
    back = jumper("JP3", groups=None, at="70 40", bridges={"12": "B.Cu"})
    tht = jumper("JP4", groups=None, at="80 40", bridges={"12": "B.Cu"})
    tht = tht.replace('(layers "F.Cu" "F.Mask")', '(layers "*.Cu" "*.Mask")')
    line = jumper("JP5", groups=None, at="90 40", bridges={}, extra=[
        '(fp_line (start -2.5 0) (end -2 0) (stroke (width 0.2) '
        '(type solid)) (layer "F.Cu") (uuid "JP5-l"))'])
    tie = jumper("JP6", at="100 40")
    text = board(off, on, back, tht, LOGO, line, ART, tie)
    held = [text[s:e] for s, e in krt_launch.held_footprints(text)]
    # off: copper 1.8 mm clear of its pads; back: a B.Cu bridge over F.Cu
    # pads; tht: the same bridge over *.Cu pads; line: a stroked fp_line
    # running into pad 1
    assert held == [on.strip(), tht.strip(), line.strip(), tie.strip()]
    assert krt_launch.held_footprints(board(LOGO, ART)) == []


def test_held_mover_fails_loud_on_a_lost_or_doubled_footprint():
    src = board(jumper("JP1"), LOGO)
    mark = krt_launch._HELD.format(0)
    for mover in (lambda c: c.replace(mark, ""), lambda c: c + mark):
        with pytest.raises(RuntimeError, match="placeholder"):
            krt_launch.keep_net_tie_copper(mover)(src)


def test_patch_rebinds_the_mover_wherever_krt_holds_it(monkeypatch):
    kw = fake_writer()
    orig = kw.move_copper_graphics_to_silkscreen
    holder = types.ModuleType("output_writer")      # imported it by name
    holder.move_copper_graphics_to_silkscreen = orig
    other = types.ModuleType("unrelated")
    other.move_copper_graphics_to_silkscreen = own = (lambda c: c)
    for mod in (kw, holder, other):
        monkeypatch.setitem(sys.modules, mod.__name__, mod)
    krt_launch._patch_net_tie_copper()
    patched = kw.move_copper_graphics_to_silkscreen
    assert patched is not orig and patched.__wrapped__ is orig
    assert holder.move_copper_graphics_to_silkscreen is patched
    assert other.move_copper_graphics_to_silkscreen is own


def test_patch_without_krt_writer_is_quiet(monkeypatch):
    monkeypatch.setitem(sys.modules, "kicad_writer", None)
    krt_launch._patch_net_tie_copper()


def test_patch_reraises_a_broken_krt_import(tmp_path, monkeypatch):
    (tmp_path / "kicad_writer.py").write_text(
        "import hwde_no_such_module_1008\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "kicad_writer", raising=False)
    with pytest.raises(ModuleNotFoundError) as exc:
        krt_launch._patch_net_tie_copper()
    assert exc.value.name == "hwde_no_such_module_1008"


def test_patch_stops_on_a_krt_without_the_mover(monkeypatch):
    monkeypatch.setitem(sys.modules, "kicad_writer",
                        types.ModuleType("kicad_writer"))
    with pytest.raises(SystemExit, match="move_copper_graphics_to_silkscreen"):
        krt_launch._patch_net_tie_copper()


def test_launcher_keeps_the_bridge_through_a_krt_script(tmp_path):
    """A stand-in KRT: the script writes through a module that imported the
    mover by name, as KRT's output_writer does."""
    (tmp_path / "kicad_writer.py").write_text(FAKE_WRITER, encoding="utf-8")
    (tmp_path / "output_writer.py").write_text(
        "from kicad_writer import move_copper_graphics_to_silkscreen\n\n\n"
        "def write(src, dst):\n"
        "    with open(src, encoding='utf-8') as f:\n"
        "        text = move_copper_graphics_to_silkscreen(f.read())\n"
        "    with open(dst, 'w', encoding='utf-8') as f:\n"
        "        f.write(text)\n", encoding="utf-8")
    (tmp_path / "route_x.py").write_text(
        "import sys\nimport output_writer\n"
        "output_writer.write(sys.argv[1], sys.argv[2])\n", encoding="utf-8")
    (tmp_path / "in.kicad_pcb").write_text(board(jumper("JP1"), LOGO, ART),
                                           encoding="utf-8")
    subprocess.run([sys.executable, str(LAUNCH), "route_x.py", "in.kicad_pcb",
                    "out.kicad_pcb"], cwd=tmp_path, capture_output=True,
                   text=True, check=True, timeout=120)
    out = (tmp_path / "out.kicad_pcb").read_text(encoding="utf-8")
    assert layer_of(out, "JP1-12") == "F.Cu"
    assert layer_of(out, "LOGO1-art") == "F.SilkS"
    assert layer_of(out, "art") == "F.SilkS"
    assert check_net_tie.check(tmp_path / "out.kicad_pcb")[0] == []


# KRT's real mover, run through the launcher: `bare` is the mover the
# launcher wrapped, `kept` what KRT's code now calls
PROBE = r'''
import sys
from pathlib import Path

import kicad_writer
import output_writer
import plane_io
from kicad_writer import move_copper_graphics_to_silkscreen as kept

bare = kept.__wrapped__
for mod in (output_writer, plane_io):
    assert mod.move_copper_graphics_to_silkscreen is kept, mod.__name__
src, out_bare, out_kept = map(Path, sys.argv[1:4])
for p in sorted(src.glob("*.kicad_pcb")):
    text = p.read_text(encoding="utf-8")
    (out_bare / p.name).write_text(bare(text), encoding="utf-8")
    (out_kept / p.name).write_text(kept(text), encoding="utf-8")
'''


def _through_krt(tmp_path, boards):
    """Write `boards` ({name: text}), run KRT's real mover on each through
    the launcher; the (bare, kept) output dirs."""
    krt = env.find_krt()
    if krt is None:
        pytest.skip("needs KiCadRoutingTools")
    src, bare, kept = (tmp_path / d for d in ("src", "bare", "kept"))
    for d in (src, bare, kept):
        d.mkdir()
    for name, text in boards.items():
        (src / f"{name}.kicad_pcb").write_text(text, encoding="utf-8")
    probe = tmp_path / "probe.py"
    probe.write_text(PROBE, encoding="utf-8")
    cp = subprocess.run(
        [sys.executable, str(LAUNCH), str(probe), str(src), str(bare),
         str(kept)], cwd=krt, capture_output=True, text=True, timeout=300,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert cp.returncode == 0, cp.stderr[-3000:]
    return bare, kept


def test_real_krt_mover_keeps_net_tie_bridges(tmp_path):
    """KRT 0.25.3's own mover keeps bridge copper (0.19.0 moved it to silk,
    #1008), with our launcher and without; logos and art still move. A
    bridge that did go to silk is test_mutant_bridge_on_silk's case."""
    jp2 = jumper("JP2", side="B", at="60 40")
    nc = jumper("JP3", groups=None, at="90 40")
    bare, kept = _through_krt(
        tmp_path, {"b": board(jumper("JP1"), LOGO, jp2, nc, ART)})
    was = (bare / "b.kicad_pcb").read_text(encoding="utf-8")
    now = (kept / "b.kicad_pcb").read_text(encoding="utf-8")
    for text in (was, now):
        assert layer_of(text, "JP1-12") == "F.Cu"
        assert layer_of(text, "JP2-12") == "B.Cu"
        assert layer_of(text, "JP3-12") == "F.Cu"
        assert layer_of(text, "LOGO1-art") == "F.SilkS"
        assert layer_of(text, "art") == "F.SilkS"
    # JP3 joins two nets and declares no net tie: its own finding (#1645)
    for d in (bare, kept):
        (v,) = check_net_tie.check(d / "b.kicad_pcb")[0]
        assert v["kind"] == "etched_copper_no_net" and v["refs"] == ["JP3"]


def _embed(lib, mod_text, back):
    """A board holding one library footprint as JP1, on the back if `back`
    (layers swapped; the geometry needn't mirror for this)."""
    name = re.match(r'\(footprint\s+"([^"]+)"', mod_text).group(1)
    text = mod_text.replace(f'(footprint "{name}"',
                            f'(footprint "{lib}:{name}" (at 50 40)', 1)
    text = text.replace('"REF**"', '"JP1"', 1)
    if back:
        for s in ("Cu", "SilkS", "Mask", "Paste", "Fab", "CrtYd", "Adhes"):
            text = (text.replace(f'"F.{s}"', f'"@.{s}"')
                    .replace(f'"B.{s}"', f'"F.{s}"')
                    .replace(f'"@.{s}"', f'"B.{s}"'))
    return HEAD + text + ")\n"


def test_stock_net_tie_footprints_pass_and_keep_their_copper(tmp_path):
    """Every net-tie footprint KiCad ships passes as shipped and comes out of
    the launched KRT mover unchanged; KRT 0.25.3's bare mover opens none."""
    fp = stock_footprints()
    if fp is None:
        pytest.skip("needs KiCad's footprint library")
    mods = sorted(p for p in fp.glob("*.pretty/*.kicad_mod")
                  if "net_tie_pad_groups" in p.read_text(encoding="utf-8"))
    if not mods:
        pytest.skip("no net-tie footprints in KiCad's library")
    boards = {f"{m.parent.stem}--{m.stem}{'--B' if back else ''}":
              _embed(m.parent.stem, m.read_text(encoding="utf-8"), back)
              for m in mods for back in (False, True)}
    bare, kept = _through_krt(tmp_path, boards)
    for name, text in boards.items():
        assert (kept / f"{name}.kicad_pcb").read_text(encoding="utf-8") == text, name
        assert check_net_tie.check(tmp_path / "src" / f"{name}.kicad_pcb")[0] == [], name
        assert check_net_tie.check(bare / f"{name}.kicad_pcb")[0] == [], name


# ------------------------------------------------------------- check_net_tie

def test_mutant_bridge_on_silk_is_caught():
    viols, seen, not_judged = check_net_tie.check(MUT)
    assert seen == {"net_ties": 1, "groups": 1, "drawn": 0} and not_judged == []
    (v,) = viols
    assert v["kind"] == "net_tie_open" and v["severity"] == "error"
    assert v["source"] == "check_net_tie" and v["refs"] == ["JP1"]
    assert v["footprint"] == "Jumper:SolderJumper-3_P1.3mm_Bridged12_Pad1.0x1.5mm"
    assert v["layer"] == "F.Cu" and v["pads"] == ["1", "2"]
    assert v["pieces"] == [["1"], ["2"]] and v["moved_to"] == "F.SilkS"
    assert v["nets"] == ["/BOOT0", "GND"]
    assert list(v["pos"]) == pytest.approx([143.35, 134.0])
    assert "JP1" in v["msg"] and "F.SilkS" in v["msg"]


def test_bridge_back_on_copper_passes(tmp_path):
    text = MUT.read_text(encoding="utf-8")
    assert text.count(MUT_BRIDGE) == 1
    p = tmp_path / "fixed.kicad_pcb"
    p.write_text(text.replace(MUT_BRIDGE, MUT_BRIDGE.replace("F.SilkS", "F.Cu")),
                 encoding="utf-8")
    viols, seen, _ = check_net_tie.check(p)
    # pad 3 stays apart: it's in no group
    assert viols == [] and seen["groups"] == 1


def test_golden_has_nothing_to_judge():
    payload, out = check_net_tie.run(["--pcb", str(GOLD)])
    assert payload["status"] == "pass" and out is None
    assert payload["nothing_to_judge"].startswith("no net tie")


def test_three_pad_group_needs_both_bridges(tmp_path):
    both = jumper(groups=("1, 2, 3",), bridges={"12": "F.Cu", "23": "F.Cu"})
    assert _judge(tmp_path, "both", both)[0] == []
    one = jumper(groups=("1, 2, 3",), bridges={"12": "F.Cu"})
    (v,) = _judge(tmp_path, "one", one)[0]
    assert v["pads"] == ["1", "2", "3"] and v["pieces"] == [["1", "2"], ["3"]]
    assert v["moved_to"] is None and v["nets"] == ["+3V3", "/BOOT0", "GND"]


def test_each_group_is_judged_on_its_own(tmp_path):
    jp = jumper(groups=("1, 2", "2, 3"), bridges={"12": "F.Cu", "23": "F.SilkS"})
    viols, seen, _ = _judge(tmp_path, "two", jp)
    assert seen["groups"] == 2
    assert [(v["pads"], v["pieces"], v["moved_to"]) for v in viols] == [
        (["2", "3"], [["2"], ["3"]], "F.SilkS")]


def test_back_side_bridge_on_silk(tmp_path):
    (v,) = _judge(tmp_path, "back",
                  jumper(side="B", bridges={"12": "B.SilkS"}))[0]
    assert v["layer"] == "B.Cu" and v["moved_to"] == "B.SilkS"


def test_arc_in_the_bridge_outline_counts(tmp_path):
    # only the arc reaches pad 2 (x 0.7..1.3): its chord stops at x 0.5
    arc = ('(fp_poly (pts (xy -1.2 -0.1) (arc (start 0.5 -0.1) (mid 0.8 0) '
           '(end 0.5 0.1)) (xy -1.2 0.1)) (stroke (width 0) (type solid)) '
           '(fill yes) (layer "F.Cu") (uuid "JP1-arc"))')
    jp = jumper(bridges={}, pads=PADS[:1] + (("2", 1.0, "/BOOT0"),),
                width=0.6, extra=[arc])
    assert _judge(tmp_path, "arc", jp)[0] == []
    chord = arc.replace("(arc (start 0.5 -0.1) (mid 0.8 0) (end 0.5 0.1))",
                        "(xy 0.5 -0.1) (xy 0.5 0.1)")
    (v,) = _judge(tmp_path, "chord", jumper(
        bridges={}, pads=PADS[:1] + (("2", 1.0, "/BOOT0"),), width=0.6,
        extra=[chord]))[0]
    assert v["pieces"] == [["1"], ["2"]] and v["moved_to"] is None


def test_group_short_of_two_pads_is_not_judged(tmp_path):
    p = tmp_path / "missing.kicad_pcb"
    p.write_text(board(jumper(groups=("1, 4",), bridges={})), encoding="utf-8")
    payload, _ = check_net_tie.run(["--pcb", str(p)])
    assert payload["status"] == "pass" and payload["violations"] == []
    assert payload["not_judged"] == ["JP1 group 1, 4: 1 of its pads on the board"]
    assert "nothing_to_judge" in payload


# ------------------------------------------- copper with no net (#1645)

def art(uid, x0, x1, y0=-0.3, y1=0.3, layer="F.Cu"):
    """A filled copper rectangle, footprint coordinates."""
    return (f'(fp_poly (pts (xy {x0} {y0}) (xy {x1} {y0}) (xy {x1} {y1}) '
            f'(xy {x0} {y1})) (stroke (width 0) (type solid)) (fill yes) '
            f'(layer "{layer}") (uuid "{uid}"))')


def _no_net(tmp_path, name, *items):
    return [v for v in _judge(tmp_path, name, *items)[0]
            if v["kind"] == "etched_copper_no_net"]


def test_mutant_undeclared_bridge_is_caught():
    viols, seen, not_judged = check_net_tie.check(MUTANTS / "etched-copper-no-net"
                                                  / "blinky2.kicad_pcb")
    assert seen == {"net_ties": 0, "groups": 0, "drawn": 1} and not_judged == []
    (v,) = viols
    assert v["kind"] == "etched_copper_no_net" and v["severity"] == "error"
    assert v["refs"] == ["JP1"] and v["layer"] == "F.Cu" and v["net"] is None
    assert v["pads"] == ["1", "2"] and v["nets"] == ["/BOOT0", "GND"]
    assert v["layers"] == ["F.Cu"] and v["area_mm2"] == pytest.approx(0.3)
    assert list(v["pos"]) == pytest.approx([143.35, 134.0])
    assert 'net_tie_pad_groups "1, 2"' in v["msg"]


def test_drawn_copper_on_one_net_or_none_warns(tmp_path):
    (v,) = _no_net(tmp_path, "one", jumper(groups=None, bridges={}, extra=[
        art("tab", -3, -1.5)]))
    assert (v["severity"], v["pads"], v["net"]) == ("warning", ["1"], "GND")
    (v,) = _no_net(tmp_path, "float", jumper(groups=None, bridges={}, extra=[
        art("strip", 3, 5)]))
    assert (v["severity"], v["pads"], v["nets"], v["net"]) == ("warning", [], [], None)
    assert v["area_mm2"] == pytest.approx(1.2) and "floats" in v["msg"]


def test_drawn_copper_that_belongs_to_a_pad_is_quiet(tmp_path):
    # inside the pad's own copper; on a side no pad is on it is not
    inside = jumper(groups=None, bridges={}, extra=[art("in", -1.6, -1.0)])
    assert _judge(tmp_path, "inside", inside)[0] == []
    (v,) = _no_net(tmp_path, "far", jumper(groups=None, bridges={}, extra=[
        art("far", -1.6, -1.0, layer="B.Cu")]))
    assert v["layer"] == "B.Cu" and v["pads"] == []
    # a custom pad's shape is the pad
    custom = jumper(groups=None, bridges={}).replace(
        '(pad "1" smd rect', '(pad "1" smd custom').replace(
        '(net "GND")', '(net "GND") (options (clearance outline) (anchor rect)) '
        '(primitives (gr_poly (pts (xy -3 -0.3) (xy 0 -0.3) (xy 0 0.3) '
        '(xy -3 0.3)) (width 0) (fill yes)))')
    viols, seen, _ = _judge(tmp_path, "custom", custom)
    assert viols == [] and seen["drawn"] == 0


def test_footprints_without_a_netted_pad_are_not_judged(tmp_path):
    bare = jumper(groups=None).replace('(net "GND")', "").replace(
        '(net "/BOOT0")', "").replace('(net "+3V3")', "")
    viols, seen, _ = _judge(tmp_path, "bare", bare, LOGO, ART)
    assert viols == [] and seen["drawn"] == 0


def test_a_chain_of_drawings_is_one_piece(tmp_path):
    # pad 1 out to the left, up, over the top and down on to pad 3
    chain = [art("a", -2.5, -1.5), art("b", -2.5, -2.0, -2, -0.3),
             art("c", -2.5, 2.5, -2.4, -2), art("d", 2.0, 2.5, -2, 0.3),
             art("e", 1.5, 2.0)]
    (v,) = _no_net(tmp_path, "chain", jumper(groups=None, bridges={}, extra=chain))
    assert v["severity"] == "error" and v["nets"] == ["+3V3", "GND"]
    # cut one link: a warning on each half
    cut = _no_net(tmp_path, "cut", jumper(groups=None, bridges={},
                                          extra=chain[:2] + chain[3:]))
    assert [(v["severity"], v["nets"]) for v in cut] == [
        ("warning", ["GND"]), ("warning", ["+3V3"])]


def test_a_plated_pad_carries_a_piece_to_the_other_side(tmp_path):
    # pad 2 plated: 1-2 on the front, 2-3 on the back, pad 3 plated too
    jp = jumper(groups=None, bridges={"12": "F.Cu", "23": "B.Cu"})
    for n in ("2", "3"):
        jp = re.sub(rf'\(pad "{n}" smd rect (.*?)\(layers [^)]*\)',
                    rf'(pad "{n}" thru_hole rect \1(drill 0.5) (layers "*.Cu")', jp)
    (v,) = _no_net(tmp_path, "tht", jp)
    assert v["pads"] == ["1", "2", "3"] and v["layers"] == ["F.Cu", "B.Cu"]
    npth = jp.replace('(pad "2" thru_hole', '(pad "2" np_thru_hole')
    assert len(_no_net(tmp_path, "npth", npth)) == 2


def test_a_net_tie_covers_only_its_own_group(tmp_path):
    both = {"12": "F.Cu", "23": "F.Cu"}
    assert _judge(tmp_path, "own", jumper())[0] == []
    (v,) = _no_net(tmp_path, "past", jumper(bridges=both))
    assert v["severity"] == "error" and v["pads"] == ["1", "2", "3"]
    # two groups don't add up to one tie of three pads
    (v,) = _no_net(tmp_path, "two", jumper(groups=("1, 2", "2, 3"), bridges=both))
    assert v["pads"] == ["1", "2", "3"]


def test_an_open_tie_is_reported_once(tmp_path):
    # the bridge drawn short of both pads: open, and floating because of it
    jp = jumper(bridges={}, extra=[art("short", -0.7, -0.6)])
    (v,) = _judge(tmp_path, "open", jp)[0]
    assert v["kind"] == "net_tie_open"
    # another footprint's floating copper still counts
    kinds = [v["kind"] for v in _judge(
        tmp_path, "both", jp, jumper("JP2", groups=None, bridges={}, at="70 40",
                                     extra=[art("strip", 3, 5)]))[0]]
    assert kinds == ["net_tie_open", "etched_copper_no_net"]


# ----------------------------------------------- slots in a net tie (#1645)

def hairpin(gap, layer="F.Cu", **kw):
    """A net tie of two 0.5 mm legs `gap` mm apart, joined at the right."""
    g = gap / 2
    legs = (f'(fp_poly (pts (xy -2 {-g - 0.5}) (xy 2 {-g - 0.5}) (xy 2 {g + 0.5}) '
            f'(xy -2 {g + 0.5}) (xy -2 {g}) (xy 1.5 {g}) (xy 1.5 {-g}) (xy -2 {-g})) '
            f'(stroke (width 0) (type solid)) (fill yes) (layer "{layer}") '
            f'(uuid "L-legs"))')
    pads = "\n".join(
        f'    (pad "{n}" smd rect (at -1.8 {y}) (size 0.4 0.4) (layers "{layer}") '
        f'(net "{net}") (uuid "L-p{n}"))'
        for n, y, net in (("1", -g - 0.25, "GND"), ("2", g + 0.25, "/BOOT0")))
    return jumper("L1", pads=(), bridges={}, extra=[legs, pads.strip()], **kw)


def _gaps(tmp_path, name, *items):
    return [v for v in _judge(tmp_path, name, *items)[0]
            if v["kind"] == "net_tie_gap"]


def _stackup(oz, layers=("F.Cu", "In1.Cu", "In2.Cu", "B.Cu")):
    rows = [f'(layer "{ln}" (type "copper") (thickness {0.035 * oz}))'
            + ("" if ln == layers[-1] else
               f' (layer "dielectric {i}" (type "core") (thickness 0.4) '
               f'(material "FR4") (epsilon_r 4.4))')
            for i, ln in enumerate(layers, 1)]
    return "  (setup (stackup " + " ".join(rows) + "))\n"


def test_mutant_fine_slot_is_caught():
    viols, _, not_judged = check_net_tie.check(MUTANTS / "net-tie-gap"
                                               / "blinky2.kicad_pcb")
    (v,) = viols
    assert v["kind"] == "net_tie_gap" and v["severity"] == "error"
    assert v["refs"] == ["L1"] and v["layer"] == "F.Cu" and not_judged == []
    assert v["gap_mm"] == pytest.approx(0.1) and v["min_mm"] == 0.127
    assert v["profile"] == "2layer_1oz" and v["length_mm"] == pytest.approx(3, abs=0.2)
    assert v["pos"][1] == pytest.approx(134.0, abs=0.01)


def test_slot_is_measured_against_the_boards_own_clearance(tmp_path):
    # 4 layers, 1 oz: 0.1016 mm
    (v,) = _gaps(tmp_path, "fine", hairpin(0.09))
    assert (v["gap_mm"], v["min_mm"], v["profile"]) == (0.09, 0.1016, "4layer_1oz")
    assert _judge(tmp_path, "at", hairpin(0.1016))[0] == []
    assert _judge(tmp_path, "wide", hairpin(0.12))[0] == []
    # 2 oz outside: 0.15 mm there, 0.1016 mm on an inner layer
    (v,) = _gaps(tmp_path, "oz2", _stackup(2), hairpin(0.12))
    assert v["min_mm"] == 0.15 and v["profile"] == "4layer_2oz"
    assert _gaps(tmp_path, "in2", _stackup(2), hairpin(0.12, layer="In1.Cu")) == []
    (v,) = _gaps(tmp_path, "back", hairpin(0.09, layer="B.Cu"))
    assert v["layer"] == "B.Cu"


def test_corners_necks_and_separate_pieces_are_no_slot(tmp_path):
    # a 0.05 mm neck is copper between its edges; a 0.08 mm notch is short
    neck = art("neck", -0.9, -0.4, -0.025, 0.025)
    assert _gaps(tmp_path, "neck", jumper(bridges={}, extra=[neck])) == []
    notch = ('(fp_poly (pts (xy -0.9 -0.3) (xy -0.69 -0.3) (xy -0.69 -0.22) '
             '(xy -0.61 -0.22) (xy -0.61 -0.3) (xy -0.4 -0.3) (xy -0.4 0.3) '
             '(xy -0.9 0.3)) (stroke (width 0) (type solid)) (fill yes) '
             '(layer "F.Cu") (uuid "notch"))')
    assert _gaps(tmp_path, "notch", jumper(bridges={}, extra=[notch])) == []
    # pad 3 0.05 mm off the bridged pair: two conductors, dfm_clearance's
    pads = PADS[:2] + (("3", 1.05, "+3V3"),)
    assert _gaps(tmp_path, "apart", jumper(pads=pads)) == []


def test_slot_closed_at_both_ends_and_two_slots(tmp_path):
    # a bridge in two bars: the slot between them is a hole in the copper
    bars = [art("up", -0.9, -0.4, -0.3, -0.04), art("dn", -0.9, -0.4, 0.04, 0.3)]
    (v,) = _gaps(tmp_path, "hole", jumper(bridges={}, extra=bars))
    assert v["gap_mm"] == pytest.approx(0.08)
    assert v["pos"] == pytest.approx([49.35, 40.0], abs=0.35)
    # three bars, two slots 0.3 mm apart: one finding each
    bars = [art("up", -0.9, -0.4, -0.5, -0.19), art("mid", -0.9, -0.4, -0.11, 0.19),
            art("dn", -0.9, -0.4, 0.26, 0.5)]
    two = _gaps(tmp_path, "two", jumper(bridges={}, extra=bars))
    assert [v["gap_mm"] for v in two] == [pytest.approx(0.07), pytest.approx(0.08)]


def test_slots_only_in_net_ties(tmp_path):
    assert _gaps(tmp_path, "plain", hairpin(0.09, groups=None)) == []


def test_a_board_the_fab_table_lacks_is_not_judged(tmp_path, monkeypatch):
    def none(*a, **k):
        raise check_net_tie.fabfloors.FabFloorError("no row for 3 layers")
    monkeypatch.setattr(check_net_tie.fabfloors, "profile", none)
    viols, _, not_judged = _judge(tmp_path, "odd", hairpin(0.05))
    assert viols == []
    assert not_judged == ["net_tie_gap: no fab clearance for this board: "
                          "no row for 3 layers"]


# --------------------------------- a net that lands on its own tie away from its pad

def bar(layer="F.Cu"):
    """A shunt bar: 20 x 2 mm of copper, a pad at each end (IN, OUT), and a
    sense pad on its lower edge near each end (KP at x -8, KN at x 8)."""
    pads = (("1", -9.5, 0, "IN"), ("2", 9.5, 0, "OUT"),
            ("3", -8, 1.4, "KP"), ("4", 8, 1.4, "KN"))
    return jumper("NT1", groups=("1, 2, 3, 4",), pads=(), bridges={}, extra=[
        art("bar", -10, 10, -1, 1, layer=layer), *(
            f'(pad "{n}" smd rect (at {x} {y}) (size 0.8 0.8) (layers "{layer}") '
            f'(net "{net}") (uuid "NT1-p{n}"))' for n, x, y, net in pads)])


def seg(x0, y0, x1, y1, net, layer="F.Cu"):
    return (f'  (segment (start {x0} {y0}) (end {x1} {y1}) (width 0.2) '
            f'(layer "{layer}") (net "{net}") (uuid "s{x0}{y0}{x1}{y1}{layer}"))\n')


def _crossed(tmp_path, name, *items):
    return [v for v in _judge(tmp_path, name, *items)[0]
            if v["kind"] == "net_tie_crossed"]


def test_mutant_sense_trace_through_its_bar_is_caught():
    viols, _, not_judged = check_net_tie.check(
        MUTANTS / "net-tie-crossed" / "blinky2.kicad_pcb")
    (v,) = viols
    assert v["kind"] == "net_tie_crossed" and v["severity"] == "error"
    assert v["refs"] == ["NT1"] and v["layer"] == "F.Cu" and v["net"] == "/BOOT0"
    assert v["copper"] == {"track": 1} and v["reach_mm"] > 8 and not_judged == []


def test_a_sense_trace_along_its_bar_is_an_error(tmp_path):
    # the bar stands at (50, 40): KP's pad at (42, 41.4), KN's at (58, 41.4)
    (v,) = _crossed(tmp_path, "along", bar(), seg(42, 41.4, 43.4, 40, "KP"),
                    seg(43.4, 40, 56, 40, "KP"), seg(56, 40, 58, 42.5, "KP"))
    assert v["severity"] == "error" and v["net"] == "KP" and v["pads"] == ["3"]
    assert v["reach_mm"] == pytest.approx(14.4, abs=0.3) and "nearer another" in v["msg"]


def test_taps_beside_the_bar_or_under_it_are_quiet(tmp_path):
    assert _crossed(tmp_path, "beside", bar(), seg(42, 41.4, 43, 43, "KP"),
                    seg(43, 43, 60, 43, "KP"), seg(58, 41.4, 58, 43.5, "KN"),
                    seg(35, 40, 40.5, 40, "IN")) == []
    assert _crossed(tmp_path, "under", bar(), seg(42, 40, 56, 40, "KP", "In2.Cu")) == []
    assert len(_crossed(tmp_path, "inner", bar("In2.Cu"),
                        seg(42, 40, 56, 40, "KP", "In2.Cu"))) == 1


def test_a_run_onto_the_bar_nearer_its_own_pad_warns(tmp_path):
    (v,) = _crossed(tmp_path, "short", bar(), seg(58, 41.4, 55.8, 39.5, "KN"))
    assert v["severity"] == "warning" and v["net"] == "KN"
    assert 1 < v["reach_mm"] < 3 and "nearer another" not in v["msg"]


def test_a_via_through_the_bar_counts(tmp_path):
    via = ('  (via (at 50 40) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") '
           '(net "KP") (uuid "v1"))\n')
    (v,) = _crossed(tmp_path, "via", bar(), via)
    assert v["copper"] == {"via": 1}


def test_cli_contract(tmp_path):
    def cli(*args):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "check_net_tie.py"), *args],
            capture_output=True, text=True, timeout=120)
    out = tmp_path / "r.json"
    assert cli("--pcb", str(MUT), "--out", str(out)).returncode == 1
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["status"] == "violations"
    assert [v["kind"] for v in rep["violations"]] == ["net_tie_open"]
    cp = cli("--pcb", str(GOLD))
    assert cp.returncode == 0 and json.loads(cp.stdout)["status"] == "pass"
    cp = cli("--pcb", str(tmp_path / "nope.kicad_pcb"))
    assert cp.returncode == 2 and json.loads(cp.stdout)["status"] == "error"
