"""eng.mutation on a toy domain that is not a circuit: a spreadsheet of
loads where every row must name a feeder, checked by a tiny checker."""
import json

from eng import mutation as em
from eng.mutation import Mutant

SHEETS = {
    "plant": [{"id": "pump", "feeder": "F1"}, {"id": "fan", "feeder": "F2"},
              {"id": "lamp", "feeder": "F1"}],
    "shop": [{"id": "saw", "feeder": "F9"}, {"id": "drill", "feeder": ""}],
}


def load(name):
    return [dict(r) for r in SHEETS[name]]


def check(rows):
    """Finds a row with no feeder; misses a feeder that doesn't exist."""
    return [{"kind": "no_feeder", "net": None, "refs": [r["id"]]}
            for r in rows if not r["feeder"]]


class DropFeeder:
    name, cls = "drop_feeder", "missing link"

    def sites(self, rows):
        return [r["id"] for r in rows if r["feeder"]]

    def apply(self, rows, site):
        new = [dict(r, feeder="") if r["id"] == site else dict(r) for r in rows]
        return Mutant(self.name, self.cls, site, new, {"refs": [site]})


class BadFeeder:
    name, cls = "bad_feeder", "wrong link"

    def sites(self, rows):
        return [r["id"] for r in rows]

    def apply(self, rows, site):
        new = [dict(r, feeder="F404") if r["id"] == site else dict(r)
               for r in rows]
        return Mutant(self.name, self.cls, site, new, {"refs": [site]})


class Broken:
    name, cls = "broken", "x"

    def sites(self, rows):
        raise RuntimeError("no")

    def apply(self, rows, site):
        return None


def test_run_scores_catch_and_false():
    rep = em.run(list(SHEETS), load, [DropFeeder(), BadFeeder()], check,
                 per_op=2, seed=1)
    assert rep["schema"] == em.SCHEMA
    assert rep["by_op"]["drop_feeder"]["rate"] == 1.0
    assert rep["by_op"]["bad_feeder"]["caught"] == 0
    # shop's drill has no feeder: one clean finding, false until triaged
    assert rep["clean_findings"] == 1 and rep["false_findings"] == 1
    # "drop" on shop has one site (saw), plant two: 3 + 4 bad = 7
    assert rep["mutants"] == 3 + 4
    assert rep["catch_rate"] == round(3 / 7, 4)


def test_triage_real_is_not_false():
    tri = [{"artifact": "shop", "kind": "no_feeder", "refs": ["drill"],
            "verdict": "real", "reason": "drill is on the spare circuit"}]
    rep = em.run(list(SHEETS), load, [DropFeeder()], check, triage=tri)
    assert rep["false_findings"] == 0 and rep["triaged_real"] == 1
    shop = next(p for p in rep["per_artifact"] if p["artifact"] == "shop")
    assert shop["real"][0]["reason"]


def test_same_seed_plants_same_faults_and_compare():
    a = em.run(list(SHEETS), load, [DropFeeder(), BadFeeder()], check, seed=3,
               per_op=1)
    b = em.run(list(SHEETS), load, [DropFeeder(), BadFeeder()], check, seed=3,
               per_op=1)
    sa = [(p["artifact"], m["op"], m["site"]) for p in a["per_artifact"]
          for m in p["mutants"]]
    sb = [(p["artifact"], m["op"], m["site"]) for p in b["per_artifact"]
          for m in p["mutants"]]
    assert sa == sb
    c = em.compare(a, b)
    assert c["catch_rate"][0] == c["catch_rate"][1] and c["flipped"] == []


def test_weighted_rate_and_errors_reported():
    rep = em.run(["plant"], load, [DropFeeder(), BadFeeder(), Broken()], check,
                 weights={"missing link": 3, "wrong link": 1})
    assert rep["catch_rate_weighted"] == 0.75
    assert rep["errors"] and rep["errors"][0]["op"] == "broken"


def test_table_and_main(tmp_path, capsys):
    rep = em.run(["plant"], load, [DropFeeder()], check)
    assert "missing link" in em.table(rep)
    f = tmp_path / "r.json"
    f.write_text(json.dumps(rep))
    assert em.main(["table", str(f)]) == 0
    assert em.main(["compare", str(f), str(f)]) == 0
    assert em.main([]) == 2
    capsys.readouterr()


def test_workers_give_same_result():
    one = em.run(list(SHEETS), load, [DropFeeder()], check, seed=2)
    two = em.run(list(SHEETS), load, [DropFeeder()], check, seed=2, workers=2)
    assert one["caught"] == two["caught"] and one["mutants"] == two["mutants"]


# --- a fault that removes or renames something must not count a clean
# finding that merely changed identity as caught.

GROUPS = {"line": [{"id": "a", "feeder": "F1"}, {"id": "b", "feeder": "F1"},
                   {"id": "c", "feeder": "F1"}]}


def load_g(name):
    return [dict(r) for r in GROUPS[name]]


def shared(rows):
    """One finding per feeder with more than one load on it."""
    by: dict = {}
    for r in rows:
        by.setdefault(r["feeder"], []).append(r["id"])
    return [{"kind": "shared", "net": f, "refs": ids}
            for f, ids in by.items() if len(ids) > 1]


class RemoveRow:
    name, cls = "remove_row", "gone"

    def __init__(self, tell):
        self.tell = tell

    def sites(self, rows):
        return ["c"]

    def apply(self, rows, site):
        new = [dict(r) for r in rows if r["id"] != site]
        return Mutant(self.name, self.cls, site, new, {"refs": ["a", "b"]},
                      gone=[site] if self.tell else [])


class RenameFeeder:
    name, cls = "rename_feeder", "renamed"

    def __init__(self, tell):
        self.tell = tell

    def sites(self, rows):
        return ["F1"]

    def apply(self, rows, site):
        new = [dict(r, feeder="F1b") for r in rows]
        return Mutant(self.name, self.cls, site, new, {"nets": ["F1b"]},
                      renamed={"F1b": "F1"} if self.tell else {})


def test_a_refs_only_change_is_not_a_catch():
    told = em.run(["line"], load_g, [RemoveRow(True), RenameFeeder(True)],
                  shared)
    untold = em.run(["line"], load_g, [RemoveRow(False), RenameFeeder(False)],
                    shared)
    assert told["caught"] == 0
    assert untold["caught"] == 2      # what the bench counted before


def test_compare_refuses_reports_of_different_benches(tmp_path, capsys):
    a = em.run(list(SHEETS), load, [DropFeeder()], check, seed=1)
    b = em.run(list(SHEETS), load, [DropFeeder()], check, seed=2)
    tri = [{"artifact": "shop", "kind": "no_feeder", "refs": ["drill"],
            "verdict": "real", "reason": "spare"}]
    c = em.run(list(SHEETS), load, [DropFeeder()], check, seed=1, triage=tri)
    assert a["triage_hash"] and a["triage_hash"] != c["triage_hash"]
    for other in (b, c):
        try:
            em.compare(a, other)
        except em.Mismatch:
            pass
        else:
            raise AssertionError("compare took a different bench")
    fa, fb = tmp_path / "a.json", tmp_path / "b.json"
    fa.write_text(json.dumps(a))
    fb.write_text(json.dumps(b))
    assert em.main(["compare", str(fa), str(fb)]) == 1
    assert "seed differs" in capsys.readouterr().err


# --- places: a finding's `at` pins it down past the whole part it names.

BOARD = {"b": {"U1": {"1": "A", "2": "B", "3": "C"}, "R1": {"1": "A"}}}


def load_b(name):
    return {k: dict(v) for k, v in BOARD[name].items()}


def pin_check(parts):
    """One finding per U1 pin that shares its connection with nothing else;
    its refs are U1 and every part on a connection called Z (a finding whose
    wording drifts with the rest of the board)."""
    out = []
    u = parts["U1"]
    others = {n for r, ps in parts.items() if r != "U1" for n in ps.values()}
    on_z = sorted(r for r, ps in parts.items() if "Z" in ps.values())
    for pin, net in u.items():
        if net not in others:
            out.append({"kind": "alone", "net": net, "at": [f"U1.{pin}"],
                        "refs": ["U1", *on_z]})
    return out


def no_places(parts):
    return [{k: v for k, v in f.items() if k != "at"} for f in pin_check(parts)]


class GrowRefs:
    """Puts a part on Z: the clean 'alone' finding at U1.2 keeps its place
    but its refs grow."""
    name, cls = "grow", "nothing"

    def sites(self, parts):
        return ["Z"]

    def apply(self, parts, site):
        new = load_b("b")
        new["R2"] = {"1": "Z"}
        return Mutant(self.name, self.cls, site, new,
                      {"at": ["U1.2"], "refs": ["R2"]})


class CutPin:
    name, cls = "cut", "open"

    def __init__(self, pin):
        self.pin = pin

    def sites(self, parts):
        return [self.pin]

    def apply(self, parts, site):
        new = load_b("b")
        new["U1"][site] = f"X{site}"
        return Mutant(self.name, self.cls, site, new, {"at": [f"U1.{site}"]})


def test_a_clean_finding_at_the_same_place_is_not_new():
    assert em.run(["b"], load_b, [GrowRefs()], pin_check)["caught"] == 0
    # without places the grown refs read as a new finding
    assert em.run(["b"], load_b, [GrowRefs()], no_places)["caught"] == 1


def test_a_finding_elsewhere_on_the_same_part_is_collateral():
    # cutting U1.1 off A gives 'alone' at U1.1 (new) and nothing at U1.2's
    # place that was not there before
    rep = em.run(["b"], load_b, [CutPin("1")], pin_check)
    m = rep["per_artifact"][0]["mutants"][0]
    assert m["caught"] and m["hits"][0]["at"] == ["U1.1"]
    assert not em.default_match({"kind": "alone", "at": ["U1.2"],
                                 "refs": ["U1"]}, {"at": ["U1.1"]})


def test_operators_draw_their_own_sites():
    a = em.run(list(SHEETS), load, [DropFeeder()], check, seed=3)
    b = em.run(list(SHEETS), load, [BadFeeder(), DropFeeder()], check, seed=3)
    site = {p["artifact"]: [m["site"] for m in p["mutants"]
                            if m["op"] == "drop_feeder"]
            for p in a["per_artifact"]}
    site_b = {p["artifact"]: [m["site"] for m in p["mutants"]
                              if m["op"] == "drop_feeder"]
              for p in b["per_artifact"]}
    assert site == site_b


def test_compare_refuses_other_operators_or_artifacts():
    a = em.run(list(SHEETS), load, [DropFeeder()], check)
    for other in (em.run(list(SHEETS), load, [BadFeeder()], check),
                  em.run(["plant"], load, [DropFeeder()], check)):
        try:
            em.compare(a, other)
        except em.Mismatch:
            pass
        else:
            raise AssertionError("compare took a different bench")
    # another checker on the same bench is the point of compare
    em.compare(a, em.run(list(SHEETS), load, [DropFeeder()],
                         lambda rows: []))


def boom(rows):
    raise ValueError("bad sheet")


def test_a_checker_fault_is_reported_per_artifact():
    rep = em.run(list(SHEETS), load, [DropFeeder()], boom)
    assert rep["mutants"] == 0 and len(rep["errors"]) == 2


def all_alone(parts):
    """One finding that names every lone U1 pin at once."""
    at = sorted(a for f in pin_check(parts) for a in f["at"])
    return [{"kind": "alone", "net": ",".join(at), "at": at,
             "refs": ["U1"]}] if at else []


def test_a_finding_that_adds_a_place_to_clean_ones_is_new():
    # clean: U1.2 and U1.3 alone; cutting U1.1 adds it to the same finding
    rep = em.run(["b"], load_b, [CutPin("1")], all_alone)
    assert rep["caught"] == 1
    assert em._seen_clean({("alone", "U1.2")}, {("alone", "U1.2")})
    assert not em._seen_clean({("alone", "U1.1"), ("alone", "U1.2")},
                              {("alone", "U1.2")})
    assert not em._seen_clean(set(), {("alone", "U1.2")})


def test_by_kind_replaces_the_expectation_for_its_kind():
    expect = {"refs": ["A"], "nets": ["n"], "kinds": ["k1", "k2"],
              "by_kind": {"k2": {"refs": ["A"], "role": "receiver"}}}
    assert em.default_match({"kind": "k1", "refs": ["B"], "net": "n"},
                            expect)
    # k2 has its own: the net no longer counts, and A must be the receiver
    assert not em.default_match({"kind": "k2", "refs": ["B"], "net": "n"},
                                expect)
    # refs are sorted by the checker, so their order says nothing
    assert not em.default_match(
        {"kind": "k2", "refs": ["A", "B"], "driver": "A", "receiver": "B"},
        expect)
    assert em.default_match(
        {"kind": "k2", "refs": ["A", "B"], "driver": "B", "receiver": "A"},
        expect)
    # a finding without the role field names no one in that role
    assert not em.default_match({"kind": "k2", "refs": ["A"]}, expect)


def check_noted(rows):
    """check, plus an info note on every row fed from F9."""
    return check(rows) + [{"kind": "far_feeder", "net": None,
                           "refs": [r["id"]], "severity": "info"}
                          for r in rows if r["feeder"] == "F9"]


def test_info_findings_are_counted_apart_from_false():
    rep = em.run(list(SHEETS), load, [DropFeeder()], check_noted)
    # shop: drill's no_feeder is false, saw's far_feeder note is info
    assert rep["clean_findings"] == 2
    assert (rep["false_findings"], rep["info_findings"]) == (1, 1)
    shop = next(p for p in rep["per_artifact"] if p["artifact"] == "shop")
    assert [f["kind"] for f in shop["info"]] == ["far_feeder"]
    assert em.false_and_info(rep) == (1, 1)
    text = em.table(rep)
    assert "false findings on 2 clean artifacts: 1 " in text
    assert "info findings on them: 1 (false and info together: 2" in text
    # a note triaged real is real, not info
    tri = [{"artifact": "shop", "kind": "far_feeder", "verdict": "real",
            "reason": "F9 is the far panel"}]
    rep2 = em.run(list(SHEETS), load, [DropFeeder()], check_noted, triage=tri)
    assert (rep2["false_findings"], rep2["info_findings"],
            rep2["triaged_real"]) == (1, 0, 1)


def test_a_report_from_before_info_splits_the_same():
    # a report written before info had its own count holds its info
    # findings in `false`: table and compare split it as they do a new one
    new = em.run(list(SHEETS), load, [DropFeeder()], check_noted)
    old = json.loads(json.dumps(new))
    old.pop("info_findings")
    for p in old["per_artifact"]:
        p["false"] += p.pop("info")
    old["false_findings"] = 2
    assert em.false_and_info(old) == (1, 1)
    assert em.table(old) == em.table(new)
    c = em.compare(old, new)
    assert c["false_findings"] == [1, 1] and c["info_findings"] == [1, 1]


def test_an_info_note_triaged_false_stays_info():
    tri = [{"artifact": "shop", "kind": "far_feeder", "verdict": "false",
            "reason": "F9 is near"}]
    rep = em.run(list(SHEETS), load, [DropFeeder()], check_noted, triage=tri)
    shop = next(p for p in rep["per_artifact"] if p["artifact"] == "shop")
    assert shop["info"] == [{"kind": "far_feeder", "refs": ["saw"],
                             "severity": "info", "triaged": True}]
    assert (rep["false_findings"], rep["info_findings"]) == (1, 1)


def test_a_check_that_fails_on_the_clean_artifact_has_no_info():
    def bad(rows):
        raise RuntimeError("no")
    rep = em.run(["shop"], load, [DropFeeder()], bad)
    assert rep["per_artifact"][0]["info"] == [] and rep["info_findings"] == 0
    assert rep["errors"][0]["error"].startswith("check:")


def test_summarize_reads_per_artifact_lists_with_no_info():
    rep = em.run(list(SHEETS), load, [DropFeeder()], check_noted)
    per = json.loads(json.dumps(rep["per_artifact"]))
    for p in per:
        p.pop("info")
    old = em.summarize(per)
    assert (old["false_findings"], old["info_findings"]) == (1, 0)


def test_a_catch_by_info_notes_alone_is_counted():
    def noted_bad(rows):
        # names a feeder that doesn't exist, but only as a note
        return check(rows) + [{"kind": "odd_feeder", "net": None,
                               "refs": [r["id"]], "severity": "info"}
                              for r in rows if r["feeder"] == "F404"]
    rep = em.run(["plant"], load, [BadFeeder()], noted_bad)
    ms = rep["per_artifact"][0]["mutants"]
    assert ms and all(m["caught"] and m["info_only"] for m in ms)
    assert ms[0]["hits"][0]["severity"] == "info"
    assert rep["caught_info_only"] == rep["caught"] == len(ms)
    assert rep["catch_rate_no_info"] == 0.0 and rep["catch_rate"] == 1.0
    assert (f"caught by info notes alone: {len(ms)} (catch rate without "
            f"them 0%)") in em.table(rep)
    # compare shows the rise a before/after reads: the same faults, now
    # caught by notes alone
    quiet = em.run(["plant"], load, [BadFeeder()], check)
    c = em.compare(quiet, rep)
    assert c["caught_info_only"] == [0, len(ms)]
    assert c["catch_rate_no_info"] == [quiet["catch_rate_no_info"], 0.0]
    # a report from before info_only had its own count
    old = {k: v for k, v in quiet.items()
           if k not in ("caught_info_only", "catch_rate_no_info")}
    c = em.compare(old, rep)
    assert c["caught_info_only"] == [0, len(ms)]
    assert c["catch_rate_no_info"] == [None, 0.0]
    # a warning catch is not info-only
    rep = em.run(["plant"], load, [DropFeeder()], check_noted)
    assert rep["caught"] and rep["caught_info_only"] == 0
    assert rep["catch_rate_no_info"] == rep["catch_rate"]
    assert "info notes alone" not in em.table(rep)


def test_a_real_verdict_with_no_reason_is_no_verdict():
    tri = [{"artifact": "shop", "kind": "no_feeder", "refs": ["drill"],
            "verdict": "real", "reason": " "}]
    rep = em.run(list(SHEETS), load, [DropFeeder()], check, triage=tri)
    assert rep["false_findings"] == 1 and rep["triaged_real"] == 0


def test_a_fault_that_crashes_the_check_is_a_miss():
    def picky(rows):
        if any(r["feeder"] == "" and r["id"] == "pump" for r in rows):
            raise ValueError("cannot read")
        return check(rows)
    rep = em.run(["plant"], load, [DropFeeder()], picky)
    # pump's mutant crashed the check: seeded, not caught, and listed
    assert rep["mutants"] == 3 and rep["caught"] == 2
    assert rep["errors"] and rep["errors"][0]["site"] == "pump"
