"""A routed trace lying along a fixed wire must not hang Freerouting (#477,
#657, #665).

stub_overlap.dsn is one net of an escaped UFBGA-64: its escape stub as a fixed
wire, a pin on a connector to reach, and the other pads as obstacles. On stock
2.2.4 the route lands on the stub at an interior point, the stub can't be split
because it is fixed, and BasicBoard.normalize_traces splits and recombines the
routed trace forever: pass 1 never ends, whatever the time limit.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "lib"))
import env  # noqa: E402
import routelib  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "freerouting" / "stub_overlap.dsn"

PROBE = '''
import app.freerouting.core.*;
import app.freerouting.management.RoutingJobScheduler;
import java.lang.management.*;
public class Probe {
  static long busy(ThreadMXBean m) {
    long ns = 0;
    for (var e : Thread.getAllStackTraces().entrySet())
      for (var f : e.getValue())
        if (f.getClassName().startsWith("app.freerouting.management.RoutingJobScheduler")) {
          ns += Math.max(0, m.getThreadCpuTime(e.getKey().threadId())); break;
        }
    return ns;
  }
  public static void main(String[] a) throws Exception {
    var s = RoutingJobScheduler.getInstance();
    var job = new RoutingJob();
    job.state = RoutingJobState.RUNNING;
    synchronized (s.jobs) { s.jobs.add(job); }
    Thread.sleep(1000);
    var m = ManagementFactory.getThreadMXBean();
    long t0 = busy(m);
    Thread.sleep(2000);
    System.out.println("cpu_before_ns=" + t0 + " busy_ms=" + (busy(m) - t0) / 1000000 + " ");
    System.exit(0);
  }
}
'''


TIDY = '''
import java.lang.reflect.*;
public class Tidy {
  static Object field(Class<?> c, Object o, String n) throws Exception {
    Field f = c.getDeclaredField(n);
    f.setAccessible(true);
    return f.get(o);
  }
  public static void main(String[] a) throws Exception {
    var pull = Class.forName("app.freerouting.board.PullTightAlgo");
    var make = Class.forName("app.freerouting.board.PullTightAlgo45").getDeclaredConstructors()[0];
    make.setAccessible(true);
    var limit = Class.forName("app.freerouting.datastructures.TimeLimit");
    for (int ms : new int[] {1000, 200}) {
      Object t = field(pull, make.newInstance(null, null, null, ms, null, 0), "time_limit");
      System.out.println("asked " + ms + " got " + field(limit, t, "time_limit") + ";");
    }
    Object late = make.newInstance(null, null, null, 1, null, 0);
    Thread.sleep(50);
    var stop = pull.getDeclaredMethod("is_stop_requested");
    stop.setAccessible(true);
    System.out.println("stops " + stop.invoke(late) + ";");
    System.exit(0);
  }
}
'''


def test_live_route_along_a_fixed_stub_finishes_and_keeps_the_stub(tmp_path):
    jar = env.find_freerouting_jar()
    java = env.find_java()
    if jar is None or java is None:
        pytest.skip("freerouting or java not installed")
    java = java[0]
    dsn = tmp_path / "b.dsn"
    dsn.write_bytes(FIXTURE.read_bytes())
    ses = tmp_path / "b.ses"
    facts = routelib.run_freerouting(java, jar, dsn, ses, rung={"mp": 1},
                                     timeout=240, stall_s=120)
    assert facts["timed_out"] is False, facts["kill_reason"]
    assert facts["rc"] == 0 and facts["ses_written"]
    text = ses.read_text(encoding="utf-8")
    assert "(type protect)" in text     # the stub is still fixed copper
    assert facts["unrouted"] == 0


def test_only_the_jar_with_the_hang_gets_the_overlay():
    ses, dsn = Path("o.ses"), Path("i.dsn")
    old = routelib.build_fr_cmd(Path("java"), Path("t/freerouting-2.2.4.jar"), dsn, ses)
    cp = old.index("-cp")    # after the JVM flags (#897)
    assert old[cp + 1].startswith(str(routelib.FR_OVERLAY))
    assert old[cp + 1].endswith("t/freerouting-2.2.4.jar")
    assert old[cp + 2] == routelib.FR_MAIN_CLASS
    assert "-jar" not in old
    new = routelib.build_fr_cmd(Path("java"), Path("t/freerouting-2.5.0.jar"), dsn, ses)
    j = new.index("-jar")
    assert new[j + 1] == "t/freerouting-2.5.0.jar" and "-cp" not in new


def test_the_overlay_carries_its_class_and_source():
    board = routelib.FR_OVERLAY / "app" / "freerouting" / "board"
    assert (board / "BasicBoard.class").read_bytes()[:4] == b"\xca\xfe\xba\xbe"
    assert "MAX_NORMALIZE_PASSES" in (board / "BasicBoard.java").read_text(encoding="utf-8")
    app = routelib.FR_OVERLAY / "app" / "freerouting"
    # #1565: the CLI class that writes a timed-out job's SES
    assert (app / "Freerouting.class").read_bytes()[:4] == b"\xca\xfe\xba\xbe"
    src = (app / "Freerouting.java").read_text(encoding="utf-8")
    assert "RoutingJobState.TIMED_OUT" in src and "hive-pcb-flow#1565" in src
    for cls in ("management/RoutingJobScheduler", "autoroute/BatchAutorouter",
                "board/PullTightAlgo"):
        assert (app / f"{cls}.class").read_bytes()[:4] == b"\xca\xfe\xba\xbe"
        assert "// pcb-flow:" in (app / f"{cls}.java").read_text(encoding="utf-8")


def test_live_queue_thread_does_not_spin_while_a_job_runs(tmp_path):
    """Stock 2.2.4 burns one core in the scheduler thread for the whole route.
    A thread dump mid-run must find that thread asleep, not runnable."""
    jar = env.find_freerouting_jar()
    java = env.find_java()
    if jar is None or java is None:
        pytest.skip("freerouting or java not installed")
    probe = tmp_path / "Probe.java"
    probe.write_text(PROBE, encoding="utf-8")
    cp = os.pathsep.join([str(routelib.FR_OVERLAY), str(jar)])
    r = subprocess.run([str(java[0]), "-cp", cp, str(probe)], capture_output=True,
                       text=True, timeout=120)
    if "compiler" in r.stderr and "not found" in r.stderr:
        pytest.skip("this java has no compiler to run the probe")
    assert r.returncode == 0, r.stderr[-800:]
    busy_ms = int(r.stdout.split("busy_ms=")[1].split()[0])
    assert busy_ms < 500, f"the queue thread used {busy_ms} ms of 2000 ms"


def test_live_a_tidy_up_gets_30_s_and_says_when_it_runs_out(tmp_path):
    """Stock 2.2.4 stops a tidy-up after 1 s of wall clock, so a slow or busy
    machine routes the same file to a different board. The overlay turns the
    callers' 1000 ms into 30 s and logs a line when a limit is reached."""
    jar = env.find_freerouting_jar()
    java = env.find_java()
    if jar is None or java is None:
        pytest.skip("freerouting or java not installed")
    probe = tmp_path / "Tidy.java"
    probe.write_text(TIDY, encoding="utf-8")
    cp = os.pathsep.join([str(routelib.FR_OVERLAY), str(jar)])
    r = subprocess.run([str(java[0]), "-cp", cp, str(probe)], capture_output=True,
                       text=True, timeout=120)
    if "compiler" in r.stderr and "not found" in r.stderr:
        pytest.skip("this java has no compiler to run the probe")
    assert r.returncode == 0, r.stderr[-800:]
    assert "asked 1000 got 30000;" in r.stdout and "asked 200 got 200;" in r.stdout
    assert "stops true;" in r.stdout
    assert "pcb-flow: a tidy-up ran out of time" in r.stdout + r.stderr


def test_live_freerouting_out_of_heap_fails_fast_as_oom(tmp_path, monkeypatch):
    """#897 planted fault: a heap cap too small for the board. The JVM must
    exit at once (ExitOnOutOfMemoryError) and the run read as oom, not hang
    in GC until the stall timer or pass as a route with nothing routed."""
    jar = env.find_freerouting_jar()
    java = env.find_java()
    if jar is None or java is None:
        pytest.skip("freerouting or java not installed")
    monkeypatch.setenv("HWDE_FR_HEAP_MB", "16")
    dsn = tmp_path / "b.dsn"
    dsn.write_bytes(FIXTURE.read_bytes())
    facts = routelib.run_freerouting(java[0], jar, dsn, tmp_path / "b.ses",
                                     rung={"mp": 1}, timeout=240, stall_s=120)
    assert facts["oom"] is True and facts["heap_mb"] == 16
    assert facts["timed_out"] is False and facts["rc"] != 0
