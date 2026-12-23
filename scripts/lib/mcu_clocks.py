"""mcu_clocks.py - check_fw's external clock rule (#1643).

 - clock_source_absent (error): the firmware, or constraints.json's
   `mcu_clocks`, runs a microcontroller from an external high-speed (hse) or
   32.768 kHz (lse) clock, and the pin that clock comes in on reaches no
   crystal, resonator or oscillator. The part waits for a clock that never
   starts: it hangs at boot, or falls back and the RTC, USB or radio is off.

What selects a clock, in this order:

 1. constraints.json `mcu_clocks`: [{ref, clock: hse|lse, mode: crystal|
    bypass|internal}]. It decides that clock of that part; "internal" says
    the firmware does not use the external one.
 2. The board's firmware folder (firmware_dirs):
    - a CubeMX .ioc: a pin's `Mode=HSE-...` or `LSE-...`, or the RTC's clock
      source set to LSE. A pin only reserved for the oscillator (a Signal
      with no Mode) is no selection.
    - an ESP-IDF sdkconfig (else sdkconfig.defaults): CONFIG_RTC_CLK_SRC_
      EXT_CRYS or EXT_OSC, and their older names.
    - a Zephyr .conf or _defconfig: CONFIG_CLOCK_CONTROL_NRF_K32SRC_XTAL or
      EXT_*. Zephyr's own default is XTAL too, but a default nobody wrote
      down is not read.
    - STM32 C sources: RCC->CR or RCC->BDCR set with HSEON or LSEON, the
      HAL's HSEState and LSEState, the LL enables, libopencm3's rcc_osc_on.
      One inside an #if is not judged: which branch is built isn't known.

A firmware selection is put on the one part of its family on the board. With
none or several, it goes to not_judged and asks for `mcu_clocks`.

The input pin comes from reference/mcu_pins.yaml's `oscillators`. From its
net the search follows two-pin resistors up to 10 kohm, capacitors,
inductors, beads and jumpers, and never crosses a ground or a supply. A
clock is a crystal, resonator or oscillator part, or another chip's clock
pin. In bypass mode any other chip's pin that can drive, or a connector,
will do. Parts not fitted do not count. A part whose oscillator pin isn't
known goes to not_judged.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent
for _p in (LIB.parent, LIB):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import checklib  # noqa: E402
import engcalc  # noqa: E402
from netlist_audit import _is_ground_name, _norm_pin, load_mcu_pins  # noqa: E402

KIND = "clock_source_absent"
CLOCKS = {"hse": "high-speed clock (HSE)", "lse": "32.768 kHz clock (LSE)"}
MODES = ("crystal", "bypass", "internal")
MAX_SERIES_OHM = 10e3
MAX_HOPS = 3
MAX_UP = 4       # folders above the board searched for its firmware
MAX_DEPTH = 8    # folders below a firmware folder
MAX_FILES = 4000
MAX_BYTES = 2_000_000
C_SUFFIXES = (".c", ".cc", ".cpp", ".cxx", ".ino")
# vendor code and build output: a library's own HSE code is no selection
SKIP_DIRS = {"build", "managed_components", "drivers", "cmsis", "third_party",
             "vendor", "external", "lib", "libs", "node_modules", "tests",
             "test", "dist", "libopencm3"}

_RAIL_RE = re.compile(r"^\+|^-?\d+V\d*$|^(VDD|VCC|VBUS|VBAT|VIN|VSYS)|^3V3|^5V", re.I)
_CLOCK_PART_RE = re.compile(r"CRYSTAL|OSCILLATOR|XTAL|TCXO|OCXO|RESONATOR", re.I)
_CLOCK_REF_RE = re.compile(r"^(Y|X|XO|OSC|XTAL|TCXO)\d*[A-Z]?$", re.I)
_CONN_RE = re.compile(r"CONN|HEADER|JACK|SOCKET|TERMINAL|TEST_?POINT|SCREW", re.I)
_CONN_REF_RE = re.compile(r"^(J|P|CN|CON|X)\d", re.I)
_CLOCK_PIN_RE = re.compile(r"(?<!S)CLK|OSC|MCO|XOUT|XTAL|32K|CKO|^OUT\d?$", re.I)
_LINK_REF_RE = re.compile(r"^(R|C|L|FB|JP|SJ|NT)\d", re.I)
_ESP_RE = re.compile(r"ESP32-?(S2|S31|S3|C2|C3|C5|C61|C6|H21|H2|H4|P4)?", re.I)
_ST_RE = re.compile(r"STM32(WBA|WB0|WB|WL|MP\d|[A-Z]\d)", re.I)


# -- what the firmware selects -------------------------------------------------

def _read(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore").replace("\r", "")
    except OSError:
        return ""


def firmware_files(root: Path) -> tuple[list[Path], bool]:
    """The files under root that can select a clock, and whether the search
    stopped at MAX_FILES."""
    out, seen = [], 0
    for here, dirs, files in os.walk(root):
        depth = len(Path(here).relative_to(root).parts)
        dirs[:] = sorted(d for d in dirs if depth < MAX_DEPTH and not d.startswith(".")
                         and d.lower() not in SKIP_DIRS and not d.lower().startswith("build"))
        for f in sorted(files):
            seen += 1
            if seen > MAX_FILES:
                return out, True
            if f.lower().endswith((".ioc", ".conf", "_defconfig") + C_SUFFIXES) \
                    or f.startswith("sdkconfig"):
                out.append(Path(here) / f)
    return out, False


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def read_ioc(text: str) -> tuple[str, dict[str, tuple[str, int]]]:
    """A CubeMX .ioc: (the part, {clock: (mode, line)})."""
    part = ""
    found: dict[str, tuple[str, int]] = {}
    for i, line in enumerate(text.splitlines(), 1):
        key, _, val = line.partition("=")
        val = val.strip()
        if key == "Mcu.UserName" or (key == "Mcu.Name" and not part):
            part = val
        elif key.endswith(".Mode") and (m := re.match(r"(HSE|LSE)-", val, re.I)):
            bypass = re.search(r"Clock-Source", val, re.I)
            found[m.group(1).lower()] = ("bypass" if bypass else "crystal", i)
        elif re.match(r"RCC\.RTC", key) and val.endswith("RTCCLKSOURCE_LSE"):
            found.setdefault("lse", ("crystal", i))
    return part, found


_IDF_RE = re.compile(r"^CONFIG_(?:ESP32(?:[A-Z]\d+)?_)?RTC_(?:CLK_SRC_EXT_(CRYS|OSC)"
                     r"|CLOCK_SOURCE_EXTERNAL_(CRYSTAL|OSC))=y", re.M)
_NRF_RE = re.compile(r"^CONFIG_CLOCK_CONTROL_NRF_K32SRC_(\w+)=y", re.M)


def read_sdkconfig(text: str) -> tuple[str, tuple[str, int] | None]:
    """An ESP-IDF sdkconfig: (IDF target or "", the 32 kHz selection)."""
    t = re.search(r'^CONFIG_IDF_TARGET="([^"]+)"', text, re.M)
    m = _IDF_RE.search(text)
    return (t.group(1) if t else "",
            ("bypass" if "OSC" in (m.group(1), m.group(2)) else "crystal",
             _line(text, m.start())) if m else None)


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


_C_SKIP_RE = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"', re.S)
_C_ON = {
    "hse": re.compile(
        r"RCC\s*->\s*CR\s*\|?=(?!=)[^;~]*\bRCC_CR_HSEON\b"
        r"|SET_BIT\s*\(\s*RCC\s*->\s*CR\s*,[^;~]*\bRCC_CR_HSEON\b"
        r"|HSEState\s*=\s*RCC_HSE_(?:ON|BYPASS)|RCC_HSE_CONFIG\s*\(\s*RCC_HSE_(?:ON|BYPASS)"
        r"|\bLL_RCC_HSE_Enable\s*\(|\brcc_osc_on\s*\(\s*(?:RCC_)?HSE\s*\)"),
    "lse": re.compile(
        r"RCC\s*->\s*(?:BDCR|CSR|CSR1)\s*\|?=(?!=)[^;~]*\bRCC_(?:BDCR|CSR|CSR1)_LSEON\b"
        r"|SET_BIT\s*\(\s*RCC\s*->\s*(?:BDCR|CSR|CSR1)\s*,[^;~]*_LSEON\b"
        r"|LSEState\s*=\s*RCC_LSE_(?:ON|BYPASS)|RCC_LSE_CONFIG\s*\(\s*RCC_LSE_(?:ON|BYPASS)"
        r"|\bLL_RCC_LSE_Enable\s*\(|\brcc_osc_on\s*\(\s*(?:RCC_)?LSE\s*\)"),
}
_C_BYPASS = {k: re.compile(
    rf"\bRCC_\w+_{u}BYP\b|\bRCC_{u}_BYPASS|LL_RCC_{u}_EnableBypass|rcc_osc_bypass_enable"
    rf"\s*\(\s*(?:RCC_)?{u}") for k, u in (("hse", "HSE"), ("lse", "LSE"))}


def _if_depth(text: str, pos: int) -> int:
    return (len(re.findall(r"^[ \t]*#[ \t]*if", text[:pos], re.M))
            - len(re.findall(r"^[ \t]*#[ \t]*endif", text[:pos], re.M)))


def read_c(text: str) -> dict[str, tuple[str, int, bool]]:
    """STM32 C source: {clock: (mode, line, inside an #if)}. A selection
    outside every #if wins over one inside."""
    text = _C_SKIP_RE.sub(_blank, text)
    out = {}
    for clock, rx in _C_ON.items():
        hits = [(_if_depth(text, m.start()) > 0, m.start()) for m in rx.finditer(text)]
        if hits:
            cond, pos = min(hits)
            mode = "bypass" if _C_BYPASS[clock].search(text) else "crystal"
            out[clock] = (mode, _line(text, pos), cond)
    return out


def _esp(text: str) -> str:
    m = _ESP_RE.search(text)
    return "ESP32" + (m.group(1) or "").upper() if m else ""


def _st(text: str) -> str:
    m = _ST_RE.search(text)
    return "STM32" + m.group(1).upper() if m else ""


def read_firmware(root: Path) -> tuple[list[dict], list[str]]:
    """Every selection under root: [{family, part, clock, mode, source}], and
    what could not be read. family is a name _family_refs understands."""
    files, cut = firmware_files(root)
    out: list[dict] = []
    notes = [f"firmware clocks: only the first {MAX_FILES} files under {root} were read"] if cut else []

    def add(family, part, clock, mode, path, line, cond=False):
        out.append({"family": family, "part": part, "clock": clock, "mode": mode, "cond": cond,
                    "source": f"{path.relative_to(root)}:{line}"})

    idf: dict[Path, list[Path]] = {}
    nrf: list[tuple[str, Path, int]] = []
    for f in files:
        low = f.name.lower()
        if low.endswith(".ioc"):
            part, found = read_ioc(_read(f))
            for clock, (mode, line) in found.items():
                add(_st(part), part, clock, mode, f, line)
        elif f.name.startswith("sdkconfig"):
            idf.setdefault(f.parent, []).append(f)
        elif low.endswith((".conf", "_defconfig")):
            text = _read(f)
            nrf += [(m.group(1), f, _line(text, m.start())) for m in _NRF_RE.finditer(text)]
        else:
            for clock, (mode, line, cond) in read_c(_read(f)).items():
                add("STM32", "", clock, mode, f, line, cond)
    for _folder, group in sorted(idf.items()):
        names = {f.name: f for f in group}
        full = [names["sdkconfig"]] if "sdkconfig" in names else \
            [f for f in group if f.name.startswith("sdkconfig.defaults")]
        texts = [(f, *read_sdkconfig(_read(f))) for f in full]
        target = next((t for _, t, _ in texts if t), "")
        for f, _t, sel in texts:
            if sel:
                own = f.name.removeprefix("sdkconfig.defaults").lstrip(".")
                add(_esp(own) or _esp(target) or "ESP32", target or "esp32", "lse", *[sel[0], f, sel[1]])
    if nrf:
        kinds = {k for k, _, _ in nrf}
        k, f, line = nrf[0]
        if len(kinds) > 1:
            notes.append("lse: the Zephyr configs disagree on the nRF's 32 kHz source ("
                         + ", ".join(f"{x[1].relative_to(root)}:{x[2]} {x[0]}" for x in nrf)
                         + "): say which in constraints.json mcu_clocks")
        elif k == "XTAL" or k.startswith("EXT"):
            add("NRF", "", "lse", "crystal" if k == "XTAL" else "bypass", f, line)
    return out, notes


def firmware_dirs(board: Path) -> list[Path]:
    """The folders that hold this board's firmware. From the board's folder
    up (MAX_UP levels, not above a .git): firmware/<board>;
    and, in the board's own folder (the one holding the .kicad_pcb, or its
    parent when that is named kicad), firmware/, fw/ or the folder itself
    when a CubeMX .ioc sits in it."""
    here = board if board.is_dir() else board.parent
    own = [here] + ([here.parent] if here.name.lower() in ("kicad", "hardware", "hw", "pcb") else [])
    names = {re.sub(r"[_ ]", "-", n.lower())
             for n in {board.stem if board.is_file() else here.name, own[-1].name}}
    d = here
    for _ in range(MAX_UP + 1):
        base = d / "firmware"
        if base.is_dir():
            named = [x for x in sorted(base.iterdir()) if x.is_dir()
                     and re.sub(r"[_ ]", "-", x.name.lower()) in names]
            if named:
                return named
        if d in own:
            for name in ("firmware", "fw"):
                if (d / name).is_dir():
                    return [d / name]
            if any(d.glob("*.ioc")):
                return [d]
        if (d / ".git").exists() or d.parent == d:
            break
        d = d.parent
    return []


# -- the board side -------------------------------------------------------------

def _texts(c: dict) -> list[str]:
    lib = c.get("libsource") or ("", "")
    return [c.get("value") or "", lib[1] or "", c.get("mpn") or "", c.get("footprint") or ""]


def _family_refs(sel: dict, comps: dict) -> list[str]:
    """The fitted parts a selection's family names. ESP32 matches only the
    first ESP32, not an S3; STM32 with no series matches any STM32."""
    fam, out = sel["family"], []
    for ref, c in sorted(comps.items()):
        texts = [t for t in _texts(c) if t]
        if c.get("dnp") or _CONN_REF_RE.match(ref):
            continue
        if fam.startswith("ESP32"):
            hit = next((x for x in map(_esp, texts) if x), "") == fam
        elif fam == "NRF":
            hit = any(re.search(r"nRF5\d", t, re.I) for t in texts)
        elif fam == "STM32":
            hit = any(re.search(r"STM32[A-Z]", t, re.I) for t in texts)
        else:
            hit = bool(fam) and next((x for x in map(_st, texts) if x), "") == fam
        if hit:
            out.append(ref)
    return out


def _osc_row(comp: dict, rows: list[dict]) -> dict | None:
    for text in _texts(comp):
        for row in rows:
            if row.get("match") and re.search(row["match"], text, re.I):
                return row
    return next((r for r in rows if r.get("generic")), None)


def pin_tokens(func: str, pin: str = "") -> set[str]:
    """The names a pin carries: PC14-OSC32_IN(PC14) is PC14 and OSC32_IN.
    KiCad 10 writes the pin number behind a name (SCL_24): dropped."""
    out = set()
    for t in re.split(r"[-/(),;\s]+", _norm_pin(func)):
        t = t.strip("_")
        out.add(t)
        if pin and t.endswith(f"_{pin.upper()}"):
            out.add(t[:-len(pin) - 1])
    return out - {""}


def _input_pins(ref: str, groups: list, pins: dict[str, tuple[str, str | None]]
                ) -> list[tuple[str, str, str | None]]:
    """[(pin number, name, net)] of the first group with a pin on the part."""
    for group in groups or []:
        want = {str(n).upper() for n in group}
        hit = [(num, func, net) for num, (func, net) in sorted(pins.items())
               if want & pin_tokens(func, num)]
        if hit:
            return hit
    return []


class Reach:
    """What a net reaches through the small two-pin parts."""

    def __init__(self, parsed: dict):
        self.nets, self.comps = parsed["nets"], parsed["components"]
        self.pins: dict[str, dict[str, str]] = {}
        for name, members in self.nets.items():
            for m in members:
                self.pins.setdefault(m["ref"], {})[m["pin"]] = name

    def _stops(self, net: str) -> bool:
        base = net.rsplit("/", 1)[-1]
        return (_is_ground_name(base) or bool(_RAIL_RE.search(base))
                or any((m.get("pintype") or "").startswith("power") for m in self.nets.get(net, [])))

    def _passes(self, ref: str) -> bool:
        if not _LINK_REF_RE.match(ref) or len(self.pins.get(ref, {})) != 2:
            return False
        if ref[0].upper() != "R":
            return True
        ohm = engcalc.parse_value((self.comps.get(ref) or {}).get("value"))
        return ohm is None or ohm <= MAX_SERIES_OHM

    def _is_clock(self, m: dict, bypass: bool) -> bool:
        ref, comp = m["ref"], self.comps.get(m["ref"]) or {}
        text = " ".join(_texts(comp) + list(comp.get("libsource") or ()))
        kind = m.get("pintype") or ""
        func = m.get("pinfunction") or ""
        conn = bool(_CONN_RE.search(text))
        if re.match(r"^(TP|H|MH|FID)\d", ref, re.I) or re.search(r"TEST_?POINT", text, re.I):
            return False
        if _LINK_REF_RE.match(ref) or re.match(r"^[DQF]\d", ref, re.I):
            return False
        if not conn and (_CLOCK_REF_RE.match(ref) or _CLOCK_PART_RE.search(text)):
            return True
        if conn or _CONN_REF_RE.match(ref):
            return bypass
        if kind.startswith(("power", "no_connect")) or kind.split("+")[0] == "input":
            return False
        return bypass or any(_CLOCK_PIN_RE.search(t) for t in pin_tokens(func, m["pin"] or ""))

    def clock(self, ref: str, net: str | None, bypass: bool) -> tuple[str | None, list[str]]:
        """(the part that clocks this net, the unfitted ones it would reach)."""
        unfitted: list[str] = []
        seen, edge = set(), [net] if net else []
        for _ in range(MAX_HOPS + 1):
            nxt = []
            for n in edge:
                if n in seen or self._stops(n):
                    continue
                seen.add(n)
                for m in self.nets.get(n, []):
                    if m["ref"] == ref or not m["ref"]:
                        continue
                    off = (self.comps.get(m["ref"]) or {}).get("dnp")
                    if self._is_clock(m, bypass):
                        if not off:
                            return m["ref"], unfitted
                        unfitted.append(m["ref"])
                    elif self._passes(m["ref"]):
                        if off:
                            unfitted.append(m["ref"])
                        else:
                            nxt += [x for x in self.pins[m["ref"]].values() if x != n]
            edge = nxt
        return None, sorted(set(unfitted))


# -- the rule --------------------------------------------------------------------

def declared(constraints: dict | None) -> list[dict]:
    """constraints.json's mcu_clocks, checked: a bad one is exit 2."""
    val = (constraints or {}).get("mcu_clocks")
    if val is None:
        return []
    if not isinstance(val, list):
        raise checklib.CheckError("constraints mcu_clocks must be a list of {ref, clock, mode}")
    out = []
    for i, e in enumerate(val):
        if not (isinstance(e, dict) and e.get("ref") and e.get("clock") in CLOCKS
                and e.get("mode", "crystal") in MODES):
            raise checklib.CheckError(f"constraints mcu_clocks[{i}] must be {{ref, clock: hse|lse, "
                                      f"mode: {'|'.join(MODES)}}}, not {e!r}")
        out.append({"ref": e["ref"], "clock": e["clock"], "mode": e.get("mode", "crystal"),
                    "source": f"constraints.json mcu_clocks[{i}]"})
    return out


def selections(parsed: dict, constraints: dict | None, dirs: list[Path]
               ) -> tuple[dict[tuple[str, str], dict], list[str]]:
    """{(ref, clock): {mode, source}} and what could not be placed."""
    comps = parsed["components"]
    out: dict[tuple[str, str], dict] = {}
    notes: list[str] = []
    for e in declared(constraints):
        if e["ref"] not in comps:
            notes.append(f"{e['source']}: {e['ref']} is not on the board")
        else:
            out[e["ref"], e["clock"]] = {"mode": e["mode"], "source": e["source"]}
    asked: dict[tuple, dict] = {}
    for root in dirs:
        sels, more = read_firmware(root)
        notes += more
        # a plain selection before a conditional one
        for s in sorted(sels, key=lambda s: s["cond"]):
            refs = _family_refs(s, comps)
            source = f"{root.name}/{s['source']}"
            if len(refs) != 1:
                what = s["part"] or s["family"]
                key = (what, s["clock"])
                if any((r, s["clock"]) not in out for r in refs) or not refs:
                    asked.setdefault(key, {"source": source, "what": what, "refs": refs, "clock": s["clock"]})
            elif (refs[0], s["clock"]) in out:
                continue
            elif s["cond"]:
                asked.setdefault((refs[0], s["clock"]), {"source": source, "refs": refs, "cond": True,
                                                         "clock": s["clock"]})
            else:
                out[refs[0], s["clock"]] = {"mode": s["mode"], "source": source}
    for a in asked.values():
        why = ("sets it inside an #if" if a.get("cond") else
               f"is for {a['what']}, and the board has "
               + (f"{len(a['refs'])} of them ({', '.join(a['refs'])})" if a["refs"] else "none"))
        notes.append(f"{a['clock']}: {a['source']} {why}: say which clock each part runs from in "
                     "constraints.json mcu_clocks")
    return out, notes


def check(parsed: dict, constraints: dict | None, dirs: list[Path], source: str,
          table: dict | None = None) -> tuple[list[dict], list[str], list[dict]]:
    """(violations, not_judged, the clocks judged)."""
    chosen, notes = selections(parsed, constraints, dirs)
    if not chosen:
        return [], notes, []
    rows = (table or load_mcu_pins()).get("oscillators") or []
    reach = Reach(parsed)
    names: dict[str, dict[str, tuple[str, str | None]]] = {}
    for ref in {r for r, _ in chosen}:
        lib = parsed["components"][ref].get("libsource")
        pins = {n: (f, None) for n, f in (parsed["libpart_pins"].get(lib) or {}).items()}
        for net, members in parsed["nets"].items():
            for m in members:
                if m["ref"] == ref:
                    pins[m["pin"]] = (m.get("pinfunction") or pins.get(m["pin"], ("",))[0], net)
        names[ref] = pins
    violations, judged = [], []
    for (ref, clock), sel in sorted(chosen.items()):
        if sel["mode"] == "internal":
            continue
        comp = parsed["components"][ref]
        part = comp.get("value") or (comp.get("libsource") or ("", ""))[1]
        row = _osc_row(comp, rows) or {}
        bypass = sel["mode"] == "bypass"
        groups = (bypass and row.get(f"{clock}_ext")) or row.get(clock)
        pins = _input_pins(ref, groups, names[ref])
        if not pins:
            notes.append(f"{clock}: {sel['source']} selects it for {ref} ({part}), and no pin of {ref} "
                         "is named as that clock's input (a module may hold the crystal itself)")
            continue
        found, off = None, []
        for _num, _func, net in pins:
            found, more = reach.clock(ref, net, bypass)
            off += more
            if found:
                break
        num, func, net = pins[0]
        judged.append({"ref": ref, "clock": clock, "mode": sel["mode"], "from": found,
                       "pin": num, "net": net, "source": sel["source"]})
        if found:
            continue
        where = " or ".join(f"pin {n} ({f})" for n, f, _ in pins)
        open_pin = net is None or net.startswith("unconnected-")
        what = ("is not connected" if open_pin and len(pins) == 1 else
                "reaches no clock source" if bypass else "reaches no crystal, resonator or oscillator")
        violations.append(checklib.violation(
            KIND, "error", None, None, None if open_pin else net, [ref],
            f"{sel['source']} runs {ref} ({part}) from an external {CLOCKS[clock]}, "
            f"{'fed in from outside' if bypass else 'a crystal'}, but its {where} {what}"
            + (f" ({', '.join(sorted(set(off)))} not fitted)" if off else "")
            + ". Fit the clock, or run the firmware from the internal one",
            source, kind=KIND, clock=clock, mode=sel["mode"], pin=num, selected_by=sel["source"]))
    return violations, notes, judged
