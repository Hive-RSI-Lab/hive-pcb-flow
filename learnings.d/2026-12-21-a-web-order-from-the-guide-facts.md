## 2026-12-21 [ordering][guide][jlcapi] A web order from the guide facts went in at the site's default copper weight
Found working #1606, 2026-12-21. guide_facts.py gave the board guide every
ordering fact but the copper weight, so a guide's "Ordering at JLCPCB"
steps never said to change it, and a design whose stackup.md asked for
2 oz could be ordered on the web at the site's default 1 oz. order_track.py
never compared the placed order's weight with the design's either, so
nothing caught it after payment.

Now releaselib.design_copper reads the design's weight (the release
attestation's bound weight, else the architecture/stackup.md Chosen
section, outer and inner) and guide_facts carries it as `copper`. A
stackup.md that names a weight no stackup id or stackups.yaml entry
derives, or an attestation that stackup.md now contradicts, is an error
(exit 1); no stackup.md at all is a `todo`. The board guide's ordering
steps set the weight from `copper`. order_track reports `copper_mismatch`
(status violations, exit 1) when the order detail's copperWeight or
insideCuprumThickness differs from the design's, and a `copper_note`
when either side states none.

Lesson: a fact the ordering form defaults is a fact the guide must carry;
check the placed order against the design, not just its status.

Triage: now L2 | target L2 | owner scripts/guide_facts.py | status done | note tests/test_guide_facts.py test_copper_weight_* (fact, named-not-derived error, attestation wins/conflict, todo); tests/test_jlcapi.py test_track_copper_* (outer/inner mismatch, match, attestation, unstated note)
