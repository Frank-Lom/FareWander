"""Import Frontier historical route candidates from the public BTS T-100 table.

T-100 reports completed monthly segments. Its rows are strictly route-candidate
evidence and never schedule, fare, seat, or current-service confirmation.
"""
import csv
import io
import json
import re
import urllib.parse
import urllib.request
import http.cookiejar
import zipfile
from datetime import UTC, datetime

from sqlalchemy import select

from .route_catalog import route_id
from .storage import ObservedRoute, RuntimeSetting

BTS_URL = ("https://www.transtats.bts.gov/DL_SelectFields.aspx?"
           "QO_fu146_anzr=Nv4+Pn44vr45&gnoyr_VQ=FMG")
MAX_ZIP_BYTES = 20 * 1024 * 1024
FIELDS = ("UNIQUE_CARRIER", "ORIGIN", "DEST", "YEAR", "MONTH", "CLASS",
          "DATA_SOURCE", "DEPARTURES_PERFORMED")


def _download_year(year: int, timeout: int = 90) -> bytes:
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    request = urllib.request.Request(BTS_URL, headers={"User-Agent": "FareWander-route-catalog/1.0"})
    with opener.open(request, timeout=20) as response:
        page = response.read(2_000_001)
    if len(page) > 2_000_000:
        raise ValueError("BTS download form exceeded its size limit")
    html = page.decode("latin1")
    start = html.lower().find('<form method="post"')
    end = html.lower().rfind("</form>")
    if start < 0 or end <= start:
        raise ValueError("BTS download form was not found")
    form = html[start:end]
    values = dict(re.findall(
        r'<input type="hidden" name="([^"]+)" id="[^"]+" value="([^"]*)"', form, re.I))
    values.update({"cboGeography": "All", "cboYear": str(year), "cboPeriod": "All",
                   "chkDownloadZip": "on", "btnDownload": "Download"})
    values.update({field: "on" for field in FIELDS})
    data = urllib.parse.urlencode(values).encode()
    req = urllib.request.Request(BTS_URL, data=data, headers={
        "Content-Type": "application/x-www-form-urlencoded", "Referer": BTS_URL,
        "User-Agent": "FareWander-route-catalog/1.0"})
    with opener.open(req, timeout=timeout) as response:
        content_type = response.headers.get("Content-Type", "")
        if "application/zip" not in content_type:
            raise ValueError(f"BTS returned an unexpected download format ({content_type[:80]})")
        length = response.headers.get("Content-Length")
        if length and int(length) > MAX_ZIP_BYTES:
            raise ValueError("BTS archive exceeded its size limit")
        payload = response.read(MAX_ZIP_BYTES + 1)
    if len(payload) > MAX_ZIP_BYTES:
        raise ValueError("BTS archive exceeded its size limit")
    return payload


def parse_bts_archive(payload: bytes, year: int) -> dict[tuple[str, str], str]:
    """Return F9 scheduled-service routes and their latest reported YYYY-MM."""
    if len(payload) > MAX_ZIP_BYTES:
        raise ValueError("BTS archive exceeded its size limit")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = [name for name in archive.namelist()
                 if name.lower().endswith(".csv") and "documentation" not in name.lower()]
        if len(names) != 1:
            raise ValueError("BTS archive did not contain exactly one route table")
        info = archive.getinfo(names[0])
        if info.file_size > 80 * 1024 * 1024:
            raise ValueError("BTS table exceeded its uncompressed size limit")
        with io.TextIOWrapper(archive.open(info), encoding="latin1", newline="") as stream:
            rows = csv.DictReader(stream)
            if not set(FIELDS).issubset(rows.fieldnames or []):
                raise ValueError("BTS route table schema changed")
            routes: dict[tuple[str, str], str] = {}
            for row in rows:
                if row.get("UNIQUE_CARRIER", "").strip() != "F9":
                    continue
                if row.get("CLASS", "").strip() != "F":
                    continue
                try:
                    if float(row.get("DEPARTURES_PERFORMED", "0") or 0) <= 0:
                        continue
                    month = int(row["MONTH"])
                except (TypeError, ValueError):
                    continue
                origin, destination = row.get("ORIGIN", "").strip().upper(), row.get("DEST", "").strip().upper()
                if not re.fullmatch(r"[A-Z]{3}", origin) or not re.fullmatch(r"[A-Z]{3}", destination):
                    continue
                if origin == destination or not 1 <= month <= 12:
                    continue
                key = (origin, destination)
                period = f"{year:04d}-{month:02d}"
                if period > routes.get(key, ""):
                    routes[key] = period
            return routes


def fetch_bts_candidates(years: tuple[int, ...] | None = None) -> dict[tuple[str, str], str]:
    if years is None:
        current = datetime.now(UTC).year
        years = (current - 1, current)
    combined: dict[tuple[str, str], str] = {}
    for year in years:
        for route, period in parse_bts_archive(_download_year(year), year).items():
            if period > combined.get(route, ""):
                combined[route] = period
    # Scan return directions too. The reverse candidate is inferred from the
    # observed pair and does not claim the reverse segment operated.
    for (origin, destination), period in list(combined.items()):
        reverse = (destination, origin)
        if period > combined.get(reverse, ""):
            combined[reverse] = period
    return combined


def import_bts_candidates(db, routes: dict[tuple[str, str], str], *, refreshed_at=None) -> int:
    """Upsert historical candidates; preserve provider-observed route rows."""
    now = refreshed_at or datetime.now(UTC)
    stamp = now.isoformat()
    source = "bts_t100_historical"
    ids = {route_id(source, origin, destination): (origin, destination, period)
           for (origin, destination), period in routes.items()}
    existing = {row.id: row for row in db.scalars(
        select(ObservedRoute).where(ObservedRoute.id.in_(ids))) } if ids else {}
    for ident, (origin, destination, period) in ids.items():
        row = existing.get(ident)
        detail_source = f"BTS T-100 historical through {period}"
        if row is None:
            db.add(ObservedRoute(id=ident, source=detail_source, route_kind="candidate",
                                 origin=origin, destination=destination,
                                 first_seen=stamp, last_seen=stamp, observations=0, enabled=True))
        elif row.route_kind == "candidate":
            row.source, row.enabled, row.last_seen = detail_source, True, stamp
    meta = {"source": "US DOT BTS TranStats T-100 Segment", "carrier": "F9",
            "status": "ready", "route_kind": "historical_candidate", "route_count": len(ids),
            "period_start": f"{min((p for p in routes.values()), default='')[:4]}-01" if routes else None,
            "period_end": max(routes.values(), default=None), "refreshed_at": stamp}
    row = db.get(RuntimeSetting, "route_catalog_refresh", with_for_update=True)
    if row is None:
        row = RuntimeSetting(key="route_catalog_refresh", value=meta, updated_at=stamp)
        db.add(row)
    else:
        row.value, row.updated_at = meta, stamp
    db.commit()
    return len(ids)


def main():
    """One-shot, safe catalog refresh for deployment and acceptance checks."""
    from .storage import make_database
    _, sessions = make_database()
    routes = fetch_bts_candidates()
    with sessions() as db:
        count = import_bts_candidates(db, routes)
    print(json.dumps({"source": "US DOT BTS TranStats T-100 Segment", "status": "ready",
                      "route_kind": "historical_candidate", "route_count": count,
                      "period_end": max(routes.values(), default=None)}), flush=True)


if __name__ == "__main__":
    main()
