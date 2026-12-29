## 2026-12-28 [assembly][check] A review found a coil that goes one way round, and the next board had it too

An RP2350 has its own 1.1 V regulator, and its datasheet says the coil "must be
marked for polarity" and fitted the right way round. A review found one of our
boards with a plain coil and no mark there. The board got a note. No check was
written.

The next RP2350 board had the same fault. It passed every gate, and nobody knew
until JLC's order form stopped on it and asked us to accept the risk: the board
"does not use the recommended crystal and polarised inductor circuitry for the
RP2350". Our placement check would have let that coil through turned either way,
because it took every two-pad coil for one that works both ways.

The rule is now one table, `reference/polarized_inductors.yaml`. The silkscreen
check, the placement check and the assembly drawing all read it, so they can't
disagree about which end the mark goes at.

Lesson: when a review finds a fault that comes from a chip's datasheet, write
the check before you close the finding. The next board with that chip has the
same fault. Keep the fact in one table that every tool reads.

Triage: now L2 | target L2 | owner scripts/check_inductor_polarity.py | status done | note tests/test_check_inductor_polarity.py; mutants coil-reversed, coil-unmarked
