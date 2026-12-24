## 2026-12-23 [gate][release] Seventy-one signed waivers would all fail the release gate
Found working #2114, 2026-12-23. On one board 71 waivers were signed over two
review rounds, each with a reason and an approver. The strict release gate also
wants `artifact`, `checker_version` and `expires` on every one. No command wrote
those, and the verify gate, which reads the same file, said nothing.

Lesson: a gate that is strict only at the end must be heard at the start. When a
lenient gate accepts what a strict one will refuse, it says so on the first run.

Now a lenient verify or dfm gate counts the entries release would refuse
(`waivers_not_release_ready`), and scripts/waiver_bind.py writes the three fields
from a report on the entries that are signed and match a finding. It never signs
one, and an entry bound to another board version is named, not bound again,
unless the caller asks for that entry by its index after a new approval.

Triage: now L1 | target L1 | owner scripts/waiver_bind.py | status done | note tests/test_waiver_bind.py
