## 2026-12-24 [attest][release] The release check refused every board and didn't say it was the one that changed
Found on all 21 released boards in hw-lab, 2026-12-24. On 2026-12-21 two hashes
in statelib.py began to cover more: a schematic's child sheets, and the pin names
in a netlist. A hash of parts/ became required too. Every release record made
before that stopped matching at once. `attest.py verify` said "input netlist:
changed since attestation" for each, the words it uses when someone rewires a
board. 16 of the 21 had no hashed file changed, and it took git history to see it.

Now a refusal carries `cause`: the board's files by path, the checker, or both,
and what the record never covered. The old forms are kept in
statelib.PAST_FORMS, and a new record holds a sha256 per file and of the checker.
What passes and what is refused did not change.

Lesson: when you change how something is hashed, keep the old form beside the
new one. Without it nobody can tell a changed board from a changed checker.

Triage: now L2 | target L2 | owner scripts/lib/attestcause.py | status done | note tests/test_attest.py pins each hash form and its past form
