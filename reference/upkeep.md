# Upkeep - every board leaves the tools better

The last step of every full run, before the order (`reference/recipes/full-run.md`,
"Run close"; `reference/tasks.yaml`, full-run). A board that only used the tools
wasted half its value: after the first pass builds the tools, each board that
gets designed improves them. `scripts/upkeep.py check` will not pass until it has.

The order waits on it: from 2026-12-03 a governed board (a workspace with
`state.json`) created on or after that date is not order-ready until the
check passes offline. `scripts/order_submit.py` writes `UPKEEP MISSING` or
`UPKEEP INCOMPLETE` into `fab/order.json` and the API legs refuse. Boards
created earlier reorder as before.

1. `scripts/upkeep.py draft --workspace <ws>` writes `<ws>/log/upkeep.json`
   with `tools_used` filled from the reports. Add the tools you ran by hand
   that left no report (an `eng` calc, a sim).
2. Fix or generalise one tool you used: the check that gave a false finding,
   the calc you had to override, the sim that needed a hand-edited input,
   the tool that covered only half this board's case. Make the change in
   pcb-flow on a branch with a test (docs/README.md, "Be critical of the
   tools"), open the PR, and record it under `improved` with the PR as `ref`.
3. The tool you wished you had: the stand-in script you wrote under the
   board, the number you worked out by hand, the review finding no check
   caught. Build it (a general tool, named by its general parent, with a
   known-answer test: the `agents/tool-reviewer.md` rules) and record it
   under `wished` with `status: built`. When it is too big for this run,
   file it instead (`gh issue create -R Hive-RSI-Lab/hive-pcb-flow --label
   enhancement --title "gap: <what it computes>"`, with the evidence paths
   and what it would have caught in the body) and record `status: filed`
   with the issue as `ref`.
4. The lesson: the LEARNINGS.md entry the run close wrote; put its heading
   under `lessons`.
5. `scripts/upkeep.py check --workspace <ws>` exits 0. An empty `improved`
   or `wished` needs its `improved_none` / `wished_none` reason, and both
   empty fails: every board teaches the tools something. Each `ref` is a PR
   or issue this run opened (`#N` or its URL), looked up on GitHub:
   `improved` and `built` take the PR, `filed` takes the issue. Each lesson
   must be a `## ` heading this run added to LEARNINGS.md (the draft notes
   the headings already there).

The record's fields and every rule the check applies are in the docstring of
`scripts/upkeep.py`.

A tool you added or changed shows in the capability map: run `bin/pcb-flow
capmap --write` in the same PR. Stand-ins you did not turn into tools stay in
the workspace. Across boards, the gap miner (`agents/gap-miner.md`,
`bin/pcb-flow gap_mine`) reads them and ranks what to build next, and
`agents/requestion.md` questions a tool that already exists.
