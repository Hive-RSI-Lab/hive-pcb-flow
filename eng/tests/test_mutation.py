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
