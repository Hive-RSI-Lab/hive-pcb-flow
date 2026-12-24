## 2026-12-21 [placement][routing][checkpoints] A board that passes every gate can still look wrong to the person

Every human checkpoint before payment was a report nobody had to answer, and
`route_quality.py` is in no gate, so a layout with long detours, zigzag traces
and parts far from what they connect to went on to the order unseen by the
person who would build it. They saw the pictures afterwards and said it looked
weird. Checkpoints 3 and 4 now wait for their answer to pictures of the board
(`picture_stop.py`), and each thing they mark is an issue that closes with the
check or rule it became. On 2026-12-23 the person said they have no time to
judge a layout, so checkpoint 3 now opens on `place_judge.py`'s scores and they
look afterwards; 4 still waits for them.

Provenance: the person's note on 2026-12-21, about a switch board's layout.

Triage: now L2 | target L2 | owner scripts/lib/stoplib.py | status done | note tests/test_picture_stops.py; tests/test_attest.py test_order_waits_for_the_persons_look_at_the_routing
