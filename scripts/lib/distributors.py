"""distributors.py - DigiKey / Mouser parametric-data clients (U15).

Why: a research task on a PART slot needs the authoritative datasheet link
and the vendor's own parametric values (the LCSC catalogue field is sometimes
the wrong rating - LEARNINGS 2026-08-08 [research][tools]: the IEC 24 A in the
"current" field vs the UL 10 A the requirement is written against). The
distributor APIs answer that deterministically; the client is built now and
EXITS 2 WITH THE EXACT MISSING CREDENTIAL until the owner registers keys
(owner-supplied prerequisite - the order_submit / jlcapi pattern).

Credentials (env vars):
    HWDE_DIGIKEY_CLIENT_ID + HWDE_DIGIKEY_CLIENT_SECRET
        developer.digikey.com -> My Apps -> create an app with the Product
        Information V4 product; the Client ID / Client Secret pair is what
        the OAuth2 client-credentials token call takes. HWDE_DIGIKEY_SANDBOX=1
        points at sandbox-api.digikey.com (sandbox keys, canned data).
    HWDE_MOUSER_API_KEY
        mouser.com/api-hub -> Search API key (a plain query-string key).
Each is also read under its pre-rename AIEE_* spelling (the skill was ai-ee
before it was hwde), then under its bare name (DIGIKEY_CLIENT_ID, ...) from the
environment, then as a file of that bare name in the secrets folder
($HWDE_SECRETS_DIR, else ~/.config/h2/secrets, where a Hive's key box saves
them). The first one set wins, in that order.

Request shapes (public docs; every network leg goes through an injectable
transport so tests pin the shapes without touching the network). Checked live
once, 2026-11-28: the DigiKey token call and the v4 keyword search (a real
part came back with price, datasheet and product links). Still UNVERIFIED LIVE
(verify-later V21): DigiKey productdetails, the sandbox host and Mouser.
A caller that reads a raw keyword-search body by hand finds the parts one
level down, under "Products" (or "ExactMatches"); use digikey_hits(), which
lookup() and distributor_bom.py share, instead of parsing it again:
    DigiKey  POST {base}/v1/oauth2/token   form: client_id, client_secret,
                                            grant_type=client_credentials
             POST {base}/products/v4/search/keyword
                  headers Authorization: Bearer <token>, X-DIGIKEY-Client-Id,
                  X-DIGIKEY-Locale-Site/Language/Currency (US/en/USD)
                  json {"Keywords": mpn, "Limit": n, "Offset": 0}
             GET  {base}/products/v4/search/{pn}/productdetails
    Mouser   POST https://api.mouser.com/api/v1/search/partnumber?apiKey=K
                  json {"SearchByPartRequest": {"mouserPartNumber": mpn,
                                                "partSearchOptions": "None"}}
Responses are normalized to ONE shape (normalize_*): provider, mpn,
manufacturer, description, datasheet_url, product_url, distributor_pn,
stock, price_breaks[{qty, unit_price, currency}], parameters{name: value},
status; DigiKey also packs[{distributor_pn, package, price_breaks}], since a
reel and a cut tape have different order numbers and price_breaks mixes them. Business errors come back as status "error" payloads, never raise;
only transport failures raise DistributorError (-> exit 2 in research.py).
"""
from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

# The skill was ai-ee before it was hwde. Every HWDE_* variable below is also
# read under its pre-rename AIEE_* spelling, so an existing credential setup
# keeps working; HWDE_ wins when both are set. A Hive's key box saves keys
# under the vendor's bare name (DIGIKEY_CLIENT_ID) as a file in
# ~/.config/h2/secrets, so the bare name is read last, from the environment and
# then from that folder, and nobody has to map the names by hand.
SECRETS_DIR_DEFAULT = "~/.config/h2/secrets"


def secrets_dir() -> str:
    return os.path.expanduser(os.environ.get("HWDE_SECRETS_DIR")
                              or SECRETS_DIR_DEFAULT)


def _secret_file(bare: str) -> str | None:
    if not bare or "/" in bare or bare.startswith("."):
        return None
    try:
        with open(os.path.join(secrets_dir(), bare), encoding="utf-8") as f:
            val = f.read().strip()
    except (OSError, UnicodeDecodeError):
        return None
    return val or None


def cred_env(name: str) -> str | None:
    """Value of `name` (an HWDE_* var): HWDE_*, then its AIEE_* twin, then the
    bare name in the environment, then a file of the bare name in
    secrets_dir()."""
    val = os.environ.get(name)
    if val or not name.startswith("HWDE_"):
        return val
    bare = name[len("HWDE_"):]
    return (os.environ.get("AIEE_" + bare) or os.environ.get(bare)
            or _secret_file(bare))


DIGIKEY_ENV = ("HWDE_DIGIKEY_CLIENT_ID", "HWDE_DIGIKEY_CLIENT_SECRET")
MOUSER_ENV = ("HWDE_MOUSER_API_KEY",)
PROVIDERS = ("digikey", "mouser")
ENV = {"digikey": DIGIKEY_ENV, "mouser": MOUSER_ENV}
REGISTER = {
    "digikey": ("register at developer.digikey.com (My Apps -> create app "
                "with the Product Information V4 product) and export "
                "HWDE_DIGIKEY_CLIENT_ID + HWDE_DIGIKEY_CLIENT_SECRET; set "
                "HWDE_DIGIKEY_SANDBOX=1 to use sandbox-api.digikey.com keys"),
    "mouser": ("register at mouser.com/api-hub (Search API) and export "
               "HWDE_MOUSER_API_KEY"),
}
DIGIKEY_BASE = "https://api.digikey.com"
DIGIKEY_SANDBOX = "https://sandbox-api.digikey.com"
MOUSER_BASE = "https://api.mouser.com"
TIMEOUT = 30.0
USER_AGENT = "hwde research (distributor client)"


class DistributorError(Exception):
    """Transport-level failure or a client misuse - the exit-2 class."""


def missing_credentials(provider: str) -> list[str]:
    if provider not in ENV:
        raise DistributorError(f"unknown provider {provider!r} "
                               f"(one of {', '.join(PROVIDERS)})")
    return [v for v in ENV[provider] if not cred_env(v)]


def credential_message(provider: str) -> str | None:
    """The exact remediation line, or None when the provider is configured."""
    missing = missing_credentials(provider)
    if not missing:
        return None
    return (f"{provider}: missing env var{'s' if len(missing) > 1 else ''} "
            f"{' and '.join(missing)} (or the name without HWDE_, e.g. "
            f"{missing[0][len('HWDE_'):]}, as an env var or a file in "
            f"{secrets_dir()}) - {REGISTER[provider]}")


# ------------------------------------------------------ calls and the limit
# DigiKey allows 1,000 product searches a day on one key, and every tool on the
# machine shares it. Each search is counted in one line: when, which agent,
# which program, the status. Never the part asked for, nor anything DigiKey
# answered: its API terms bar keeping that.
CALLS_MAX = 2_000_000   # bytes; the older half goes when the file grows past it


def calls_log() -> Path:
    """HWDE_DIGIKEY_CALLS, else ~/.cache/hwde/digikey_calls.tsv."""
    own = os.environ.get("HWDE_DIGIKEY_CALLS")
    home = os.environ.get("HWDE_HOME") or Path.home() / ".cache" / "hwde"
    return Path(own) if own else Path(home) / "digikey_calls.tsv"


def note_call(url: str, status) -> None:
    """Count one answered DigiKey product search. Token calls and the sandbox
    don't use up the limit. Never raises: a count must not fail a lookup."""
    if not url.startswith(f"{DIGIKEY_BASE}/products/"):
        return
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    who = re.sub(r"\s", "_", os.environ.get("H2_NAME") or "-")
    prog = re.sub(r"\s", "_", Path(sys.argv[0] or "-").name or "-")
    try:
        log = calls_log()
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > CALLS_MAX:
            rows = log.read_text(encoding="utf-8").splitlines(True)
            log.write_text("".join(rows[len(rows) // 2:]), encoding="utf-8")
        with log.open("a", encoding="utf-8") as f:
            f.write(f"{now}\t{who}\t{prog}\t{status}\n")
    except (OSError, ValueError):
        pass


def calls_by_day() -> list[tuple[str, str, str, int, int]]:
    """(UTC day, agent, program, calls answered, calls refused at the limit),
    newest day first, then the biggest user."""
    try:
        rows = calls_log().read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []
    n: dict[tuple, list[int]] = {}
    for row in rows:
        f = row.split("\t")
        if len(f) == 4:
            n.setdefault((f[0][:10], f[1], f[2]), [0, 0])[f[3] == "429"] += 1
    by_use = sorted(n.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))
    return [(*k, *v) for k, v in
            sorted(by_use, key=lambda kv: kv[0][0], reverse=True)]


def reset_time(headers) -> str:
    """When a 429 says the day's calls come back, as 2027-01-02T00:00Z, or ""
    when it doesn't say."""
    h = {str(k).lower(): str(v) for k, v in dict(headers or {}).items()}
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d)(:\d\d(\.\d+)?)?Z$",
                 h.get("x-ratelimit-resettime", "").strip())
    if m:
        return m.group(1) + "Z"
    wait = h.get("retry-after", "").strip()
    if not re.fullmatch(r"\d{1,6}", wait):
        return ""
    # a whole minute later, so the time given is never too early
    at = datetime.now(timezone.utc) + timedelta(seconds=int(wait) + 59)
    return at.strftime("%Y-%m-%dT%H:%MZ")


# ---------------------------------------------------------------- transport
def http_transport(method: str, url: str, headers: dict | None = None,
                   data: dict | None = None, json_body: dict | None = None,
                   timeout: float = TIMEOUT) -> dict:
    """{status, json, text, resets}; `resets` is when a 429 says the calls come
    back, else "". Raises DistributorError on DNS/TLS/timeout."""
    import httpx
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    try:
        with httpx.Client(timeout=timeout) as client:
            r = client.request(method, url, headers=hdrs, data=data,
                               json=json_body)
    except httpx.HTTPError as exc:
        raise DistributorError(f"transport failure: {type(exc).__name__}: "
                               f"{exc}") from exc
    try:
        body = r.json()
    except ValueError:
        body = None
    note_call(url, r.status_code)
    return {"status": r.status_code, "json": body, "text": r.text,
            "resets": reset_time(r.headers) if r.status_code == 429 else ""}


# ------------------------------------------------------------------ DigiKey
class DigiKeyClient:
    def __init__(self, client_id: str, client_secret: str, transport=None,
                 sandbox: bool = False, locale: tuple = ("US", "en", "USD")):
        if not client_id or not client_secret:
            raise DistributorError("DigiKeyClient needs client_id + secret")
        self.client_id = client_id
        self.client_secret = client_secret
        self.transport = transport or http_transport
        self.base = DIGIKEY_SANDBOX if sandbox else DIGIKEY_BASE
        self.locale = locale
        self._token: str | None = None

    @classmethod
    def from_env(cls, transport=None) -> "DigiKeyClient":
        missing = missing_credentials("digikey")
        if missing:
            raise DistributorError(credential_message("digikey"))
        return cls(cred_env("HWDE_DIGIKEY_CLIENT_ID"),
                   cred_env("HWDE_DIGIKEY_CLIENT_SECRET"),
                   transport=transport,
                   sandbox=cred_env("HWDE_DIGIKEY_SANDBOX") == "1")

    def token(self) -> str:
        if self._token:
            return self._token
        resp = self.transport("POST", f"{self.base}/v1/oauth2/token",
                              headers={"Content-Type":
                                       "application/x-www-form-urlencoded"},
                              data={"client_id": self.client_id,
                                    "client_secret": self.client_secret,
                                    "grant_type": "client_credentials"})
        body = resp.get("json") or {}
        tok = body.get("access_token") if isinstance(body, dict) else None
        if resp.get("status") != 200 or not tok:
            raise DistributorError(
                f"DigiKey token call failed: HTTP {resp.get('status')} "
                f"{str(resp.get('text') or '')[:200]}")
        self._token = tok
        return tok

    def _headers(self) -> dict:
        site, lang, cur = self.locale
        return {"Authorization": f"Bearer {self.token()}",
                "X-DIGIKEY-Client-Id": self.client_id,
                "X-DIGIKEY-Locale-Site": site,
                "X-DIGIKEY-Locale-Language": lang,
                "X-DIGIKEY-Locale-Currency": cur,
                "Content-Type": "application/json",
                "Accept": "application/json"}

    def keyword(self, keywords: str, limit: int = 5) -> dict:
        return self.transport("POST", f"{self.base}/products/v4/search/keyword",
                              headers=self._headers(),
                              json_body={"Keywords": keywords,
                                         "Limit": int(limit), "Offset": 0})

    def details(self, product_number: str) -> dict:
        return self.transport(
            "GET", f"{self.base}/products/v4/search/"
                   f"{quote(product_number, safe='')}/productdetails",
            headers=self._headers())


def normalize_digikey(product: dict) -> dict:
    desc = product.get("Description") or {}
    man = product.get("Manufacturer") or {}
    variations = product.get("ProductVariations") or []
    breaks = []
    dpn = None
    packs = []   # reel, cut tape...: each has its own order number and prices
    for v in variations:
        dpn = dpn or v.get("DigiKeyProductNumber")
        own = [{"qty": b.get("BreakQuantity"),
                "unit_price": b.get("UnitPrice"),
                "currency": "USD"} for b in v.get("StandardPricing") or []]
        breaks += own
        packs.append({"distributor_pn": v.get("DigiKeyProductNumber"),
                      "package": (v.get("PackageType") or {}).get("Name"),
                      "price_breaks": own})
    params = {}
    for p in product.get("Parameters") or []:
        name = p.get("ParameterText")
        if name:
            params[name] = p.get("ValueText")
    # v4 leaves QuantityAvailable out when a part has none on hand; its
    # package types still say how many each holds (0 when out), so take the
    # largest of those rather than report no stock figure at all.
    stock = product.get("QuantityAvailable")
    if stock is None:
        per_type = [v.get("QuantityAvailableforPackageType")
                    for v in variations]
        per_type = [q for q in per_type if isinstance(q, int)]
        stock = max(per_type) if per_type else None
    datasheet = product.get("DatasheetUrl")
    if isinstance(datasheet, str) and datasheet.startswith("//"):
        datasheet = "https:" + datasheet   # v4 gives some as //mm.digikey.com
    return {
        "provider": "digikey",
        "mpn": product.get("ManufacturerProductNumber"),
        "manufacturer": man.get("Name"),
        "description": (desc.get("DetailedDescription")
                        or desc.get("ProductDescription")),
        "datasheet_url": datasheet,
        "product_url": product.get("ProductUrl"),
        "distributor_pn": dpn,
        "stock": stock,
        "unit_price": product.get("UnitPrice"),
        "price_breaks": breaks,
        "packs": packs,
        "parameters": params,
        "status": ((product.get("ProductStatus") or {}).get("Status")),
    }


def digikey_hits(body: dict) -> list[dict]:
    """Normalized parts of a v4 keyword-search reply: its Products, else its
    ExactMatches (a reply can carry the exact part only there)."""
    prods = body.get("Products") or body.get("ExactMatches") or []
    return [normalize_digikey(p) for p in prods if isinstance(p, dict)]


# ------------------------------------------------------------------- Mouser
class MouserClient:
    def __init__(self, api_key: str, transport=None):
        if not api_key:
            raise DistributorError("MouserClient needs an api_key")
        self.api_key = api_key
        self.transport = transport or http_transport

    @classmethod
    def from_env(cls, transport=None) -> "MouserClient":
        if missing_credentials("mouser"):
            raise DistributorError(credential_message("mouser"))
        return cls(cred_env("HWDE_MOUSER_API_KEY"), transport=transport)

    def part_number(self, mpn: str, option: str = "None") -> dict:
        return self.transport(
            "POST", f"{MOUSER_BASE}/api/v1/search/partnumber?apiKey="
                    f"{quote(self.api_key, safe='')}",
            headers={"Content-Type": "application/json",
                     "Accept": "application/json"},
            json_body={"SearchByPartRequest": {"mouserPartNumber": mpn,
                                               "partSearchOptions": option}})

    def keyword(self, keyword: str, records: int = 5) -> dict:
        return self.transport(
            "POST", f"{MOUSER_BASE}/api/v1/search/keyword?apiKey="
                    f"{quote(self.api_key, safe='')}",
            headers={"Content-Type": "application/json",
                     "Accept": "application/json"},
            json_body={"SearchByKeywordRequest": {
                "keyword": keyword, "records": int(records),
                "startingRecord": 0}})


def _price(txt) -> float | None:
    if txt is None:
        return None
    s = str(txt)
    keep = "".join(ch for ch in s if ch.isdigit() or ch in ".,")
    keep = keep.replace(",", "")
    try:
        return float(keep) if keep else None
    except ValueError:
        return None


def normalize_mouser(part: dict) -> dict:
    params = {}
    for a in part.get("ProductAttributes") or []:
        name = a.get("AttributeName")
        if name:
            params[name] = a.get("AttributeValue")
    breaks = [{"qty": b.get("Quantity"), "unit_price": _price(b.get("Price")),
               "currency": b.get("Currency")}
              for b in part.get("PriceBreaks") or []]
    stock = part.get("AvailabilityInStock")
    try:
        stock = int(str(stock).replace(",", "")) if stock not in (None, "") \
            else None
    except ValueError:
        stock = None
    return {
        "provider": "mouser",
        "mpn": part.get("ManufacturerPartNumber"),
        "manufacturer": part.get("Manufacturer"),
        "description": part.get("Description"),
        "datasheet_url": part.get("DataSheetUrl"),
        "product_url": part.get("ProductDetailUrl"),
        "distributor_pn": part.get("MouserPartNumber"),
        "stock": stock,
        "unit_price": breaks[0]["unit_price"] if breaks else None,
        "price_breaks": breaks,
        "parameters": params,
        "status": part.get("LifecycleStatus"),
    }


# ------------------------------------------------------------------- lookup
def lookup(mpn: str, providers=PROVIDERS, limit: int = 5,
           transport=None) -> dict:
    """{results: {provider: {status, hits[], error?}}, missing: {provider:
    message}}. A provider without credentials is reported, not raised; a
    transport failure raises DistributorError."""
    results: dict = {}
    missing: dict = {}
    for prov in providers:
        msg = credential_message(prov)
        if msg:
            missing[prov] = msg
            results[prov] = {"status": "no_credentials", "hits": []}
            continue
        if prov == "digikey":
            client = DigiKeyClient.from_env(transport=transport)
            resp = client.keyword(mpn, limit=limit)
            body = resp.get("json") or {}
            if resp.get("status") != 200 or not isinstance(body, dict):
                results[prov] = {"status": "error", "hits": [],
                                 "http_status": resp.get("status"),
                                 "error": str(resp.get("text") or "")[:300]}
                continue
            hits = digikey_hits(body)
            results[prov] = {"status": "pass", "hits": hits,
                             "count": body.get("ProductsCount", len(hits))}
        elif prov == "mouser":
            client = MouserClient.from_env(transport=transport)
            resp = client.part_number(mpn)
            body = resp.get("json") or {}
            errs = body.get("Errors") if isinstance(body, dict) else None
            if resp.get("status") != 200 or not isinstance(body, dict) or errs:
                results[prov] = {"status": "error", "hits": [],
                                 "http_status": resp.get("status"),
                                 "error": (str(errs)[:300] if errs else
                                           str(resp.get("text") or "")[:300])}
                continue
            sr = body.get("SearchResults") or {}
            hits = [normalize_mouser(p) for p in sr.get("Parts") or []][:limit]
            results[prov] = {"status": "pass", "hits": hits,
                             "count": sr.get("NumberOfResult", len(hits))}
    return {"mpn": mpn, "results": results, "missing": missing}
