## 2026-12-24 [placement][check] The crystal was never measured, so three boards had it too far off

Reading another project's list of what an agent should check on a board turned
up a rule this one had only as an uncovered line (ANA-10): the crystal sits
close to the chip it clocks. No check measured it. Run over 93 saved boards,
the new one found three with a crystal 14.9 to 27.9 mm from its chip, and both
of our own test boards with one at 15.9 mm. The place gate had passed all
three boards.

Microchip gives the number, 12 mm. ST only says as close as possible.

On our test board usbbuck4 the seed did it. `placement.groups` tied the load
capacitors to the crystal, but nothing tied the crystal to its chip, so the pair
drifted. A group can now name the anchor's `pin`, and a member can have members
of its own: that crystal went from 15.2 mm to 4.5 mm with its capacitors still
beside it. Nobody traced how the three saved boards came to be that way.

Lesson: a failure mode that no script covers is a list of checks to write. Take
the ones where a chip maker prints a number, since a check needs no judgment
there. Run the new check over the saved boards before it merges: that shows
whether it fires on good boards too.

Triage: now L2 | target L2 | owner scripts/check_crystal.py | status done | note tests/test_check_crystal.py; mutant crystal-far
