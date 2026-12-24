# Freerouting 2.2.4, five classes patched

`app/freerouting/board/BasicBoard.java`, `app/freerouting/board/PullTightAlgo.java`,
`app/freerouting/Freerouting.java`,
`app/freerouting/management/RoutingJobScheduler.java` and
`app/freerouting/autoroute/BatchAutorouter.java` are Freerouting's files at tag
v2.2.4 (commit 20f1a72), each with one change below, and the `.class` files next
to them are those files compiled.
`routelib.build_fr_cmd` puts this folder ahead of `freerouting-2.2.4.jar` on the
classpath, so the jar itself stays the upstream one. Freerouting is GPL-3.0
(https://github.com/freerouting/freerouting); these files are under its licence,
not the module's MIT (NOTICE).

## BasicBoard: normalize_traces bounded (#477, #657, #665)

**The defect.** A routed trace that lies along a fixed wire of its own net and
ends at a corner or interior point of it can't split the fixed wire (deletion is
forbidden), so `PolylineTrace.split` splits the routed trace, `normalize`
recombines it, and the top-level call reports a change on every pass. The loop
never ends and the router logs nothing. `route_escape`'s stubs (#477) and locked
tracks with a near-axis jog (#657, #665) both trigger it; which boards do depends
on where the routes happen to land, so a check of the DSN can't predict it.
`tests/fixtures/freerouting/stub_overlap.dsn` is a one-net repro.

**The change.** After 50 passes the loop stops, logs a line starting
`pcb-flow: normalize_traces stopped`, and leaves the traces as they are. Runs that
never reach 50 passes don't change.

## Freerouting: the CLI ends a timed-out job and writes its SES (#1565)

**The defect.** The CLI waits for the job to reach COMPLETED or TERMINATED,
checking every 500 ms, and writes the SES only on COMPLETED. At
`--router.job_timeout` the router stops, the job turns COMPLETED, and the
scheduler's monitor thread turns it TIMED_OUT on its next 1 s tick. A check that
misses that window waits for ever with no SES written: about 1 run in 4, until
`run_freerouting`'s hard kill.

**The change.** The wait also ends on TIMED_OUT and CANCELLED, and a TIMED_OUT
job's output (the board as the last pass left it, what a COMPLETED write saves)
is written too, with a log line starting `pcb-flow: saved the output file after
the job timed out`. This is what upstream did in edcecf3 (2.4.1). Jobs that end
COMPLETED don't change.

## RoutingJobScheduler: the queue thread sleeps while a job runs

**The defect.** The thread that starts queued jobs loops with no pause as long as
the job list holds a job, and a running job stays in the list. It sorts and copies
a one-item list for the whole route, using one core that the router can't use.

**The change.** `while` is `if`, so the loop reaches its own 250 ms sleep. A job
starts at most 250 ms later.

## BatchAutorouter: no recount of every net after every item

**The defect.** After each item `autoroute_pass` built a `RatsNest` of the whole
board for two numbers in a trace message, and up to four times a second it built
another plus the board statistics for the GUI's progress. On a 10-layer board with
770 open connections that was about a third of the routing thread's time.

**The change.** The trace message no longer has the two counts, and progress updates
come at most every 10 s. Each pass still ends with a full count. Neither number
feeds the search.

**Measured** with Java Flight Recorder on that board, 3:40 of pass 1: the queue
thread's half of the processor samples is gone, and the search gets 91 % of the
routing thread. It ended with 759 open connections against 762, so this frees a
core more than it joins wires.
A route that finishes inside its time limit writes the same SES byte for byte: checked
on three boards; on the largest, one pass of 279 connections, processor time went
from 13.4 s to 8.3 s. A route cut off by its time limit can differ, as any two
such runs can.

## PullTightAlgo: a tidy-up gets 30 s of wall clock, not 1 s

**The defect.** After each connection the router tidies the traces near it, and every
caller gives that 1000 ms of wall clock "to prevent an endless loop". An ordinary
tidy-up on a big board takes longer than that on a slow or busy machine. It stops
halfway, the next connections meet different copper, and the same file routes to a
different board from there on.

**The change.** A limit of 1000 ms counts as 30000 ms. When a tidy-up does reach it,
the log gets a line starting `pcb-flow: a tidy-up ran out of time`: that route can
depend on the machine's speed, so don't compare it with another run.

**Measured** on two machines, one about half as fast as the other, on three boards
of 700 to 1200 open connections: ULX3S for 11 rounds, OrangeCrab and ButterStick for
8. With 30 s both wrote the same SES byte for byte on all three, and no tidy-up
reached the limit. The slowest took between 8 and 16 s, on the slower machine. With
1 s the two had parted on ULX3S in round 4 (396 open connections against 392). The
faster machine also had tidy-ups past 1 s, so two runs on one busy machine could part
too. A route cut off by its time limit still differs.

## Remove them

when the tools move to a later Freerouting: 2.5.0 has `MAX_NORMALIZE_ITERATIONS`
and the CLI fix, and `build_fr_cmd` only overlays the 2.2.4 jar.

## Rebuild

With a JDK 25, from this folder, the jar copied in for the build only; only the
`.class` files are kept:

    javac -implicit:none -nowarn -proc:none -sourcepath /nonexistent \
      -cp freerouting-2.2.4.jar -d . app/freerouting/board/BasicBoard.java \
      app/freerouting/board/PullTightAlgo.java app/freerouting/Freerouting.java \
      app/freerouting/management/RoutingJobScheduler.java \
      app/freerouting/autoroute/BatchAutorouter.java

A runtime with no `javac` program often still has the compiler:
`java -m jdk.compiler/com.sun.tools.javac.Main` takes the same arguments.

Check that `javap -p` lists the same members as the jar's class, so only the
method bodies changed.
