"""eng.sim.models: the safety check and the store, with a fake download."""
import hashlib
import io
import zipfile

import pytest

from eng.sim import models

LIB = b"""* a vendor model
.SUBCKT OPAX inp inn vcc vee out PARAMS: GBW=1MEG
+ SR=1
R1 inp inn 1e12
E1 out 0 VALUE = { LIMIT(V(inp,inn)*1e5, -5, 5) }
.ENDS OPAX
"""


@pytest.mark.parametrize("bad", [".control\nshell rm -rf /\n.endc",
                                 ".include /etc/passwd", ".LIB x.lib",
                                 ".tran 1u 1m", ".frobnicate",
                                 "*# shell touch pwned", "  *#echo x",
                                 ".temp 125", ".options reltol=0.1"])
def test_check_text_refuses_anything_that_runs(bad):
    r = models.check_text(LIB.decode() + bad + "\n")
    assert not r["ok"] and "refused" in r["reason"]


def test_check_text_reads_pins_and_dialect():
    r = models.check_text(LIB.decode())
    assert r["ok"] and r["subckts"] == {"OPAX": ["inp", "inn", "vcc", "vee",
                                                  "out"]}
    assert r["dialect"] == "pspice"
    plain = models.check_text(".model D1 D(is=1e-14)\n")
    assert plain["ok"] and plain["models"] == ["D1"]
    assert plain["dialect"] == "spice"
    assert not models.check_text("R1 a b 1k\n")["ok"]
    assert "no subckt" in models.check_text(LIB.decode(), "OTHER")["reason"]
    assert "over" in models.check_text("*" * (models.MAX_BYTES + 1))["reason"]


def test_variants_strip_package_and_reel():
    v = models._variants("opa333aidbvr")
    assert v[0] == "OPA333AIDBVR" and v[-1] == "OPA333"
    assert models._variants("LM358-TR")[0] == "LM358"


def zipped(name, data):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(name, data)
        z.writestr("readme.txt", b"x")
    return b.getvalue()


def store(tmp_path, index, payload):
    calls = []

    def opener(url):
        calls.append(url)
        if isinstance(payload, Exception):
            raise payload
        return payload
    return models.ModelStore(index, cache=tmp_path, opener=opener), calls


ROLES = ["inp", "inn", "vcc", "vee", "out"]


def test_fetch_then_cache_with_a_pinned_hash(tmp_path):
    sha = hashlib.sha256(LIB).hexdigest()
    idx = {"OPA9": {"url": "https://x/opax.lib", "subckt": "OPAX",
                    "roles": ROLES, "sha256": sha, "aliases": ["OPAY"]}}
    s, calls = store(tmp_path, idx, LIB)
    r = s.resolve("OPA9IDR")
    assert r["status"] == "fetched" and r["pinned"] and r["roles"] == ROLES
    assert r["pins"] == ROLES and r["dialect"] == "pspice"
    assert (tmp_path / "OPA9.lib").read_bytes() == LIB
    assert s.resolve("opay")["status"] == "cached" and len(calls) == 1


def test_a_changed_file_or_bad_roles_is_missing(tmp_path):
    idx = {"OPAX": {"url": "u", "subckt": "OPAX", "sha256": "0" * 64}}
    s, _ = store(tmp_path, idx, LIB)
    r = s.resolve("OPAX")
    assert r["status"] == "missing" and "does not match" in r["reason"]
    assert not (tmp_path / "OPAX.lib").exists()
    sha = hashlib.sha256(LIB).hexdigest()
    s, _ = store(tmp_path, {"OPAX": {"url": "u", "roles": ["a", "b"],
                                     "sha256": sha}}, LIB)
    r = s.resolve("OPAX")
    assert r["status"] == "missing" and "roles" in r["reason"]


def test_missing_reasons(tmp_path):
    s, _ = store(tmp_path, {}, LIB)
    assert "no vendor model" in s.resolve("LM358")["reason"]
    pin = {"url": "u", "sha256": "0" * 64}
    s, _ = store(tmp_path, {"A1": pin}, OSError("down"))
    assert "fetch failed" in s.resolve("A1")["reason"]
    s = models.ModelStore({"A1": pin}, cache=tmp_path, fetch=False)
    assert "fetching is off" in s.resolve("A1")["reason"]
    bad = LIB + b".control\nshell id\n.endc\n"
    s, _ = store(tmp_path, {"A1": {"url": "u", "sha256":
                                   hashlib.sha256(bad).hexdigest()}}, bad)
    assert "refused" in s.resolve("A1")["reason"]
    s, calls = store(tmp_path, {"A1": {"url": "u"}}, LIB)
    r = s.resolve("A1")
    assert "no sha256" in r["reason"] and r["status"] == "missing"
    assert not calls


def test_a_stale_cache_is_fetched_again(tmp_path):
    old = LIB + b"* rev A\n"
    idx = {"OPAX": {"url": "u", "subckt": "OPAX",
                    "sha256": hashlib.sha256(old).hexdigest()}}
    s, _ = store(tmp_path, idx, old)
    assert s.resolve("OPAX")["status"] == "fetched"
    idx["OPAX"]["sha256"] = hashlib.sha256(LIB).hexdigest()
    s, calls = store(tmp_path, idx, LIB)
    r = s.resolve("OPAX")
    assert r["status"] == "fetched" and r["pinned"] and len(calls) == 1
    assert (tmp_path / "OPAX.lib").read_bytes() == LIB
    assert s.resolve("OPAX")["status"] == "cached"


def test_zip_member_and_local_path(tmp_path):
    sha = hashlib.sha256(LIB).hexdigest()
    s, _ = store(tmp_path, {"OPAX": {"url": "u", "member": "opax.lib",
                                     "sha256": sha}},
                 zipped("models/OPAX.LIB", LIB))
    r = s.resolve("OPAX")
    assert r["status"] == "fetched" and r["pinned"]
    s, _ = store(tmp_path / "b", {"OPAX": {"url": "u", "sha256": sha}},
                 _two_libs())
    assert "needs a 'member'" in s.resolve("OPAX")["reason"]
    p = tmp_path / "local.lib"
    p.write_bytes(LIB)
    s = models.ModelStore({"OPAX": {"path": str(p)}}, cache=tmp_path / "c")
    r = s.resolve("OPAX")
    assert r["status"] == "local" and r["lib"] == str(p.resolve())
    assert r["note"].startswith("no sha256")


def _two_libs():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("a.lib", LIB)
        z.writestr("b.lib", LIB)
    return b.getvalue()


def test_except_keeps_a_different_die_off_the_model():
    s = models.ModelStore({"TL072": {"url": "u", "except": ["TL072H"]},
                           "OPA9": {"url": "u", "aliases": ["OPAY"]}},
                          fetch=False)
    assert s.lookup("TL072CDR")["key"] == "TL072"
    assert s.lookup("TL072ACP")["key"] == "TL072"
    assert s.lookup("TL072HIDR") is None and s.lookup("tl072h") is None
    assert s.lookup("OPAY")["key"] == "OPA9"


def test_the_shipped_index_lists_no_unconfirmed_aliases():
    import pathlib
    import yaml
    ref = pathlib.Path(__file__).resolve().parents[2] / "reference"
    idx = yaml.safe_load((ref / "spice_models.yaml").read_text())["models"]
    store_ = models.ModelStore(idx, fetch=False)
    assert store_.lookup("TL072HIDR") is None
    assert store_.lookup("OPA1613") is None
    assert store_.lookup("OPA1612AIDR")["key"] == "OPA1612"
