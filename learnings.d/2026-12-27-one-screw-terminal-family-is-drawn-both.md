## 2026-12-27 [placement][mating] One screw terminal family is drawn both ways round
Found on a USB-C power board whose output terminal, a DB301V-5.0-4P-BU-S, the
mating check named as unjudged (hw-lab k5429), 2026-12-27.

The 16 DB301V parts found at LCSC sit on 15 footprints. A straight 0.6 mm wire at every
pin of the vendor's model, as its own footprint places it, gets in from local +y
on ten of them (4.0 to 6.8 mm) and from local -y on four (3.0 mm on the 3.81 mm
pitch, 6.7 mm on the two 5.0 mm BU-P parts). It gets under 1 mm in from the other
side on all fourteen. The fifteenth, 3.96-2P-GN-S, has no 3D model, so it has no
row and stays unjudged. So a 5.0 mm 2-pole faces out at 180 degrees on the top
edge if it is the green one and at 0 if it is the blue BU-P one.

The pad rule is no help here: it reads eight of the fourteen backwards and the
other six not at all.

The wire has to be thin. A 1.2 mm one stopped after 1 mm at the true entry of
three parts. An earlier note asked for 6 mm or more from the entry face, and
ten of the fourteen are right at 3.0 to 5.1 mm.

Lesson: measure every size of a terminal family before it gets a row, and leave a
size nobody measured out of the table.

Triage: now L2 | target L2 | owner reference/connector_mating.yaml | status done | note tests/test_mating.py (test_db301v_is_known_size_by_size_and_a_new_size_is_not_guessed, test_two_db301v_sizes_at_one_spot_get_opposite_answers), tests/test_cross_stage.py; the wire rule is in agents/librarian.md
