# Drawing a schematic for people

A schematic is a document. Somebody who has never seen the board should be able
to open it, find the part they care about, and see why each value is what it is.
`scripts/schem_draw.py` draws one from a **plan**: a short Python file, written by
an agent that read the design notes, that says which parts belong together, where
they sit and what to explain. The tool does the wires, symbols, boxes and page.

`scripts/schem_layout.py` still draws any sheet that has no plan. It knows
geometry, not circuits, so use a plan for every board somebody will read.

## The order of work

1. **Understand the board first.** Read `requirements.md`, `architecture/`,
   `design/`, `log/` and the generator in `kicad/gen/`. Say in one sentence what
   each group of parts does. If you can't, keep reading.
2. **List what there is**: `schem_draw.py --sch kicad/B.kicad_sch --list` prints
   every part, pin and net.
3. **Write the plan** at `kicad/gen/drawing.py`. A board of several sheets takes a
   folder `kicad/gen/drawing/` with one file for each sheet, named like the sheet
   (`power.py` for `power.kicad_sch`).
4. **Draw it elsewhere and look**: `--plan kicad/gen/drawing.py --out-dir OUT --png`
   writes a picture of each page and each section. Open every one. The lint finds
   words on words, names on no wire, wires through parts, pins and supply
   symbols, and a wire so close along a word that the two print as one; only
   looking finds an odd shape, a lonely part or a box that is mostly empty. `--only SHEET` draws one sheet.
5. **Draw it in place**: the same command without `--out-dir`. It writes only when
   the netlist is identical and ERC is no worse. When it doesn't write, the report's
   `refused` and the terminal say what changed. Add `--png` and the pictures go to a
   folder under `$TMPDIR`, named in `pictures`. Then run the `erc` gate,
   `drc_routed` and `dfm` again if the board has them recorded, and replace
   `reports/schematic.pdf`.

Commit the plan with the board. `schlib` finds it the next time the generator
runs, so a changed value is redrawn the same way. `schem_layout.py` leaves a sheet
drawn from a plan alone.

## What good looks like

- **One section, one job.** 3 to 12 parts, numbered in the order the power or the
  signal flows, which is also the order on the page: "1  USB power in", "2  Battery charger". A title says what the
  section is, not the part number. Under it, one plain line on what it does.
- **Reads left to right.** Inputs on the left of a chip, outputs on the right,
  supply on top, ground at the bottom. Leave a gap (`-`) between groups of pins.
- **Short wires inside a section, names between sections.** If a wire has to go
  round something, move the part. Support parts sit at the pin they serve.
- **Decoupling in a row**, on one rail, next to the chip it is for.
- **Say why, briefly.** A sum for each value that was worked out ("0.595 V x
  (1 + 732k / 100k) = 4.95 V"), how each strap or mode pin is set, what a jumper
  does. Two to five lines. Skip what the drawing already shows.
- **A graph or a table where it answers a question**: load current against battery
  voltage, a filter's response, what each header pin is for. Not for decoration.
- **Plain words.** Write for somebody clever who doesn't know this board. Don't
  put review history, ticket numbers or "see above" on the page.
- **The real symbol.** A diode, switch or transistor is drawn with `put`, an op amp
  or a comparator with `amp` and a logic gate with `gate`, never as a box from
  `ic`: the lint names each. Two transistors in one package are two
  calls with `half=`, two diodes that share a pin are one `pair`, a
  bridge rectifier is `bridge`, and a transformer or a common-mode choke is `coils`. A connector says what each pin is for, with `says=`.
- **True.** Work every sum out again from the values drawn, and put the sum on the
  page. Don't copy it from `decisions.md`: one there left out a resistor and was
  1 V wrong. When a number comes from off the page, say where. Take each number from the board's own files or the datasheet, or work
  it out from the values drawn. Say "assumed" or "about" when it is. Leave out
  what you can't back.
- **One page if it fits on A3.** A first page that explains the board is for one
  with about 60 parts or more: the
  sheet boxes placed in the order of the flow, joined by straight wires
  (`for n in names: s.wire(a[n], b[n])`), and a `blocks()` diagram of the main
  signal and the supplies from where they come in to where they end. `flow()` is
  for a plain row of steps. Of 25 such pages drawn without `blocks()`, new readers
  gave 20 a 3 or less, mostly because no supply path was on the page. Say in each
  box which parts do the job, and its sheet: that puts the page number in.
  The pages are numbered in the order the plan calls `s.sheet()`.
- A4 when it is easy to read there, A3 when not. Two calm pages beat one full one,
  but the tool can't move parts between sheets: that is the generator's job.
  The sections, title and title block have 266 x 179 mm on A4 and 389 x 266 mm on
  A3. When the report's `fits` says "A3 if it were 6 mm shorter", tighten the
  plan (a note beside instead of below, a smaller gap), don't take the bigger page.
  `fits` also says when the bottom quarter or more of a page is empty. `boxes_mm`
  gives the size each section needs, to plan the rows with.
- **Upright A2 instead of a level one.** A sheet too full for A3 can stay in one
  piece: `p.upright()` turns the paper, and an A2 is then 420 mm wide, like an A3.
  Its text is as big on a screen and the reader scrolls down. Keep each row under
  389 mm. Split the sheet instead when no net name of its own would change: a
  name like `/meas/NTC1` holds the sheet's name, and the board file uses it.
- **Look early.** `--draft --out-dir DIR --png` draws what is placed so far and
  lists everything still missing under `draft`.
- **A red cross is a part nobody fits.** KiCad draws it. Say what it is in the
  section's `says`: "A red cross is a bare pad."

## The plan

```python
def draw(p):
    p.title("LiPo charger and 5 V boost", "PCB-0021-A.  Runs a 5 V gadget from one cell.")

    s = p.section("boost", "1  5 V boost", "Lifts the battery to a steady 5 V, up to 1 A.")
    u = s.ic("U2", (10, 4), left="VIN - EN", right="VOUT - FB", top="SW", bottom="GND")
    c = s.bank(u["VIN"].left(12), ["C10", "C14"])          # side by side, one rail
    s.wire(c[-1].start, u["VIN"])
    s.power(c[0].start)
    d = s.chain(u["VOUT"].right(3), ["R10", "R11"])        # the divider, top to bottom
    s.wire(u["VOUT"], d[0].start)
    s.wire(d[0].end, u["FB"])
    s.note("0.595 V x (1 + 732k / 100k) = 4.95 V", title="Output voltage", side="right")

    a = p.about("How it works")
    a.flow([("Battery", "3.0 to 4.2 V"), ("Boost U2", "4.95 V")])
    p.rows(["boost"])
```

One unit is 2.54 mm, the pitch of a chip's pins; y goes down; use steps of 0.5.
Each section has its own origin, and its box is fitted round what you draw.

You never say what connects to what. Each pin's net comes from the sheet, and a
wire between two different nets is an error. A pin the plan leaves open gets its
power symbol, its net name or its no-connect by itself, so start with the parts
and add wires where they help. A pin the symbol hides under another pin joins that
pin's net.

| Call | What it does |
|---|---|
| `p.section(key, title, purpose)` | a box; returns `s` |
| `p.about(title)` | the box along the foot of the page |
| `p.rows([a, b], [c, (d, e)])` | the boxes on the page: rows, `( )` stacks, `[ ]` inside a stack is a row. A stack ends level with its neighbour only if each box grows 12 mm or less, and a box reaches the end of its row only if it nearly does already: put small boxes in a stack beside a tall one. `"flags"` in a row places the power flags box, which else goes at the foot. `p.flag_rows(across=4)` puts four nets in each of its rows, for a sheet with many supplies |
| `s.ic(ref, at, left=, right=, top=, bottom=, w=, h=, says=)` | a chip or connector as a box. Pins by number or name, `-` is a gap. A name takes every pin called that. Call it again with the same ref, here or in another section, for the rest of a big chip. `says={"1": "5 V in"}` writes what a pin is for inside the box. At the top and bottom the words lie level, so keep them short: `says={"5 6 7 8": "V+"}` writes them once for pins side by side. Its pins get longer when a number is, like H10 or A4-B9 |
| `s.put(ref, at, dir)` | a part with a usual symbol: R, C, L, diode, LED, transistor, crystal, switch, test point. The pin on `at`'s net lands there, `dir` is where it goes. `pin=` picks the pin, `kind=` the symbol, `text=` the side of the name, `flip=` puts a transistor's gate on the right, `half="2 6 1"` draws one of a pair (gate or base, drain or collector, source or emitter). A MOSFET with a source pin of its own for the gate drive gets that pin under the gate. A pin joined to nothing, like the spare gate pin of a GS66516T, gets a stub with its cross beside the gate. A diode whose symbol only numbers its pins needs `anode="2"`, or once for the page `p.anodes(D1="2")`, which `bank` and `chain` follow too: read it from the datasheet. A surge diode like SMBJ15A is drawn one-way, SMBJ15CA two-way. A crystal with two case pins is drawn as a crystal in its case. `kind="clamp", pins="3 2 1"` is a dual diode between two rails: middle, top cathode, bottom anode. The signal's wire can run straight through it. `kind="shunt", pins="1 2 3"` is a TLV431: REF, cathode, anode. `kind="spdt", pins="2 1 3"` is a changeover or slide switch: slider, the contact it is drawn on, the other contact. The pins of its metal case come out at the bottom. `kind="pot", pins="2 1 3"` is a trimmer: wiper, the end drawn first, the other end. A part RV1 with two pins is drawn as a varistor, and TH1 as a thermistor (`kind="ntc"`). `kind="photo"` is a light sensor with two pins: a transistor that light turns on, collector first |
| `s.relay(ref, at, coil="1 8", contacts="3 2 4 / 6 7 5")` | a relay as its coil and its contacts at rest. One set for each arm: the arm's pin, the contact it rests on, the contact it moves to, `-` for one the relay doesn't have. Read them from the datasheet. The first arm's pin lands on `at`, `pin=` picks another. Arms are on the left, `flip=True` puts them on the right. Call it again with the same ref for a set or the coil that belongs elsewhere |
| `s.opto(ref, at, led="1 2", out="4 3")` | an opto-isolator as its LED and the transistor its light switches on: the anode and cathode, then the collector and emitter. `kind="switch"` is a light-driven relay (photo-MOS), drawn as an open switch between its two contacts. Read the pins from the datasheet. The anode lands on `at`, `pin=` picks another. The LED is on the left, `flip=True` puts it on the right. Call it again with the same ref for the next channel of the chip |
| `s.amp(ref, at, plus="3", minus="2", out="1", top="8", bottom="4")` | an op amp or a comparator as a triangle, with its supplies and other pins on its slopes. Read the pins from the datasheet. The minus input is the upper one, `plus_up=True` swaps them. `out="1 8"` is the plus and the minus output of an amplifier that has both. `says={"2 7": "guard"}` writes what the first or the last pins of a slope are for. The plus input lands on `at`, `pin=` picks another. `flip=True` puts the output on the left. `text="below"` moves its name under it. Call it again with the same ref for the next amplifier of the chip, and give the supplies once |
| `s.gate(ref, at, "and", "1 2", "3", top="14", bottom="7")` | a logic gate or a buffer in its usual shape: `buffer`, `not`, `and`, `nand`, `or`, `nor`, `xor`, `xnor`, with `schmitt=True` for Schmitt inputs. Inputs left, upper one first, output right. An enable goes in `top=` or `bottom=` beside the supplies, and `low="1"` puts a bubble on one that works when it is low. A shape that the 74-series number in the part's value contradicts is refused. The first input lands on `at`, `pin=` picks another. `flip=True` puts the output on the left. `text="below"` moves its name under it. Call it again with the same ref for the next gate of the chip, and give the supplies once |
| `s.pair(ref, at, ends="1 2", joined="3")` | two diodes in one case that share a pin, like a BAV70: each diode's own pin, then the shared one. They share the cathode, `common="anode"` is for a BAW56. `kind="schottky"` or `"zener"` draws that sort, `kind="tvs"` two two-way surge diodes, like a PESD5V0S2BT. Read the pins from the datasheet. The first of `ends` lands on `at`, `pin=` picks another. The shared pin is on the right, `flip=True` puts it on the left. Two diodes in a row between two rails, like a BAV99, are `put` with `kind="clamp"` |
| `s.bridge(ref, at, ac="1 2", dc="3 4")` | a bridge rectifier in one case, as its four diodes: the two AC pins, then the plus and the minus. Read them from the datasheet. The first AC pin lands on `at`, `pin=` picks another. The AC pins are on the left, `flip=True` puts them on the right |
| `s.coils(ref, at, left="1 2 3 / 5 4", right="8 11", dots="3 5 8")` | a transformer as its windings on both sides of its core. One set for each winding, top to bottom: its two ends, with any tap between them. `free="6 / 7 9"` is the pins that join nothing, left and right. `across="1 2 / 4 3"` lays the windings flat, one under the other, each with its left and right pin: for a common-mode choke, or a current transformer. `pitch=3` puts those further apart, `core=False` leaves out the core's lines. Take pins and dots from the datasheet, and leave `dots=` out if it shows none. The first pin lands on `at`, `pin=` picks another, `flip=True` swaps the sides |
| `s.chain(at, refs, dir, gap=)` | parts in series. Give a gap of 2 where the point between them needs its name |
| `s.bank(at, refs)` | parts side by side between the same two nets |
| `s.mark(ref, at)` | a mounting hole or fiducial. A hole that joins a net gets a pin at the bottom: `s.power(s.mark("H1", (0, 0)).start)` |
| `s.sheet(name, at, title=, says=, left=, right=)` | the box of another sheet. `DATA[0..7]` on a side is the wires DATA0 to DATA7 as one line |
| `p.bus("FLASH", "CLK CMD RST_N")` | wires with other names that run as one line: then `{FLASH}` goes on the boxes' sides. Call it before the boxes |
| `s.wire(a, b, ...)` | level first, then upright; `route="vh"` the other way. Returns the last point |
| `s.label(at, side)`, `s.power(at)`, `s.name(at)` | a net's name on a stub, its power symbol, its name on the wire. A name above or below its point runs to the right; `turn="left"` runs it the other way |
| field `Variant` = `DNP` on a part | drawn with a red cross; say in a note why the place is there |
| `s.note(text, title=, side=)`, `s.text(at, text)` | words under or beside the drawing, or at a point |
| `s.table(rows)`, `s.plot(curves, x=, y=, points=)`, `s.flow(steps)` | a table, a line graph, boxes with arrows |
| `s.blocks(grid, links, name=(title, words, sheet), ...)` | a block diagram whose arrows branch and come back. `grid`: rows of names, `-` for an empty place. `links`: `"a > b: words"` a signal, `"a <> b"` both ways, `"a => b => c"` a supply, `"a <=> b"` a supply both ways (a battery) |

A part has `.start`, `.end` and `part["PIN"]`: points on the pins' nets. A point
moves with `.left(n)`, `.right(n)`, `.up(n)`, `.down(n)`, `.out(n)`, `.to_x(p)`,
`.to_y(p)`. On a transistor `.start` is the drain or collector and `.end` the
source or emitter, whichever way round it is drawn. A P-channel part has its source
at the top, so write `q["S"]` and `q["D"]` there.

A sheet that already has a chip in several units keeps them: `ic` and `half=` look
for the unit that has the pins you ask for. One box takes the pins of one unit.

On a board of several sheets, each name that carries on elsewhere gets the page after
it, like "p 5", and an arrow for the way the signal goes. You don't write either:

- The page numbers sit beside the name, under it or over it, wherever is free. They
  never make the page bigger. Names with no room are in the report's
  `no_room_for_pages`: move what is in the way if the reader needs the number.
  A sheet file that is used twice gets none, because it prints as two pages.
- The arrow comes from the pin types in the symbols, on every sheet the net reaches.
  When they don't say (a chip whose pins are all "passive"), the name gets a plain
  box with no arrow. Give the symbol its real pin types to get the arrow.

**Many wires between two boxes** run as a few thick lines. Group the wires that do one
job, give each group the same name on every box it joins, and write above the line what
it is for. Nothing else changes: on the other sheets each wire keeps its own name and its
page number, and a box there called "Wire groups" holds the line's name and lists its
wires. The netlist stays the same, and taking the group out of the plan gives the single
wires back. On the other sheet a grouped wire's name stands over its wire, so leave a
gap between it and a name with a flag above it.

Three things that catch people out:

- **A chip in two boxes** becomes U1A and U1B in KiCad. If the board file names the
  chip's unused pins, the routed board check then fails on each. Look first, and
  draw such a chip as one box.
- **A part marked "do not fit"** gets KiCad's red cross. Say on the page what it is:
  "A red cross is a bare pad."
- **A supply symbol at the end of a sideways part**, or a name on a chip's top pin,
  lands on the part's own name. Add 2 or 3 units of wire.

A plan is Python, so a sum in a note can be worked out in the plan and a graph
can be computed. Keep it short: a plan of 60 lines for 40 parts is usual.
Two worked examples are PCB-0021-A (one sheet) and PCB-0002-A (four) in hwde-boards.
