## 2026-12-02 [full-run][research][knowledge] A phase that waits for research can usually start beside it: hand the late records over as a diff, not as a restart
Found timing the design path with the design-stage bench (a972f/design-bench), 2026-12-02.
On today's main, full-run waited at P2 exit for every gap task's researcher
-> second-reader -> fix -> re-read loop before P3 started, and again at P3
exit for the layout researchers before P4. On usbc_ldo those two waits were
P2 10.3-19.3 min and P3 31.3-39.1 min of a 47.5 min run: about a third of
the wall time with the part-sourcer and the schematic agents idle. Neither
wait was needed for most of the work. P3's part choice reads the knowledge
records, but only the few a gap task adds can change a pick. P4 never reads
part-level records at all (they inject into P3, P6 and P7 spawns).

The fix starts P3 as soon as P2's research tasks are open and records what
P3's spawns were given (`knowledge.py --select --out log/select-P3.json`).
At the P2 join, once every P2 task is closed and coverage re-run, `--select
--since` that file re-runs the same selection over today's pool and names
what differs from what the early spawn read: `new_ids`, `changed_ids` (same
id, rewritten) and `dropped_ids` (refuted or withdrawn). It exits 1 while P2
research is still open. A part-sourcer re-check gets its first-pass inputs
plus just those records, and changes a pick where, had the record been in
its first pass, it would have chosen differently. The P3-exit layout research runs through P4 and joins
before P5. The model still makes each choice, and it makes it again only
where new evidence arrived. Where else it applies: any stage that waits on
a slow producer whose output changes few of its decisions. Start it on what
exists, keep a receipt of what it read, and give it the difference at the
join.

Triage: now L1 | target L2 | owner scripts/knowledge.py | status open | note the join is a recipe step the orchestrator must run; a run-closing check that every early spawn's --since select was run would make it L2
