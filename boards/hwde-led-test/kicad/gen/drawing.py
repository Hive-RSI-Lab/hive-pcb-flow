"""How the LED test board's schematic is drawn: schem_draw.py runs draw(p). The nets come from the sheet itself."""


def draw(p):
    p.title("LED test board",
            "hwde-led-test.  Lights one green LED from a 5 V supply.")

    s = p.section("led", "1  Power in and LED", "4.75 to 5.25 V goes in at J1. R1 sets the LED's current.")
    j = s.ic("J1", (0, 0), right="1 - 2", w=8, says={"1": "+", "2": "-"})
    c = s.put("C1", j["1"].right(8), "down")
    r = s.put("R1", c.start.right(12), "down")
    d = s.put("D1", r.end.down(5), "down")
    s.wire(j["1"], c.start, r.start)
    s.wire(r.end, d.start)
    s.label(r.end.down(2), "right")
    s.power(j["1"].right(3))
    s.note("J1 has no reverse protection. Swapped wires put up to\n5.25 V backwards across D1, which is rated for 5 V.", "Check + and - first")

    s = p.section("sum", "2  LED current", "D1 drops 2.6 to 3.1 V at 5 mA (datasheet).")
    s.plot([([4.75, 5.0, 5.25], [4.57, 5.11, 5.64], "2.6 V LED"), ([4.75, 5.0, 5.25], [3.51, 4.04, 4.57], "3.1 V LED")],
           x="Supply, V", y="LED current, mA", size=(26, 10), ylim=(3, 6), xlim=(4.75, 5.25))
    s.note("Lowest: (4.75 V - 3.1 V) / 470 ohm = 3.5 mA\nHighest: (5.25 V - 2.6 V) / 470 ohm = 5.6 mA\nD1 is rated for 30 mA.", "From the values drawn")
    p.rows(["led", "sum"])
