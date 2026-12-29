import csv
import io
import zipfile
from datetime import UTC, datetime

from sqlalchemy import select

from farewander.bts_route_catalog import import_bts_candidates, parse_bts_archive
from farewander.route_catalog import route_id
from farewander.storage import ObservedRoute, RuntimeSetting, ScanTask
from farewander.worker import route_departure_date, route_priority, scan_route_candidates


def archive(rows):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as output:
        text = io.StringIO(newline="")
        writer = csv.DictWriter(text, fieldnames=["UNIQUE_CARRIER", "ORIGIN", "DEST", "YEAR",
            "MONTH", "CLASS", "DATA_SOURCE", "DEPARTURES_PERFORMED"])
        writer.writeheader()
        writer.writerows(rows)
        output.writestr("T_T100_SEGMENT_ALL_CARRIER.csv", text.getvalue())
    return payload.getvalue()


def row(**overrides):
    result = {"UNIQUE_CARRIER": "F9", "ORIGIN": "DFW", "DEST": "LAS", "YEAR": "2026",
              "MONTH": "9", "CLASS": "F", "DATA_SOURCE": "D", "DEPARTURES_PERFORMED": "10.00"}
    result.update(overrides)
    return result


def test_bts_parser_keeps_only_frontier_scheduled_performed_route_candidates():
    parsed = parse_bts_archive(archive([
        row(), row(MONTH="7", DEPARTURES_PERFORMED="4.00"),
        row(UNIQUE_CARRIER="WN"), row(CLASS="L"), row(DEPARTURES_PERFORMED="0.00"),
        row(ORIGIN="XX"), row(DEST="DFW"),
    ]), 2026)
    assert parsed == {("DFW", "LAS"): "2026-09"}


def test_bts_import_is_idempotent_and_never_overwrites_provider_observed_route(client):
    now = datetime(2026, 12, 29, tzinfo=UTC)
    routes = {("DFW", "LAS"): "2026-09", ("LAS", "DFW"): "2026-09"}
    with client.app.state.sessions() as db:
        observed_id = route_id("frontier_http_unofficial", "DFW", "LAS")
        db.add(ObservedRoute(id=observed_id, source="frontier_http_unofficial",
            route_kind="provider_observed", origin="DFW", destination="LAS",
            first_seen=now.isoformat(), last_seen=now.isoformat(), observations=1, enabled=True))
        db.commit()
        assert import_bts_candidates(db, routes, refreshed_at=now) == 2
        assert import_bts_candidates(db, routes, refreshed_at=now) == 2
        rows = list(db.query(ObservedRoute).all())
        bts_rows = [item for item in rows if item.source.startswith("BTS T-100")]
        assert len(bts_rows) == 2 and all(item.route_kind == "candidate" for item in bts_rows)
        assert db.get(ObservedRoute, observed_id).route_kind == "provider_observed"
        status = db.get(RuntimeSetting, "route_catalog_refresh").value
        assert status["status"] == "ready" and status["period_end"] == "2026-09"


def test_admin_schedule_exposes_catalog_update_interval_and_route_cycle_estimate(client):
    headers = {"Authorization": "Bearer test-admin-" + "a" * 32}
    result = client.put("/api/admin/schedule", headers=headers, json={
        "interval_seconds": 43200, "max_wishes_per_run": 30, "history_days": 30,
        "audit_days": 90, "discovery_enabled": True, "discovery_budget_per_run": 6,
        "discovery_origins": ["DFW", "LAS"], "discovery_catalog_refresh_days": 45,
    })
    assert result.status_code == 200
    assert result.json()["discovery_catalog_refresh_days"] == 45
    dashboard = client.get("/api/admin/dashboard", headers=headers).json()
    assert dashboard["schedule"]["discovery_enabled"] is True
    assert dashboard["route_catalog_status"]["estimated_full_cycle_hours"] is not None
    assert client.put("/api/admin/schedule", headers=headers, json={
        "interval_seconds": 43200, "max_wishes_per_run": 30, "history_days": 30,
        "audit_days": 90, "discovery_catalog_refresh_days": 1,
    }).status_code == 422


def test_booking_window_dates_use_origin_local_day_and_separate_early_booking():
    from types import SimpleNamespace
    now = datetime(2026, 12, 30, 2, tzinfo=UTC)  # Dec 29 evening in DFW.
    domestic = SimpleNamespace(origin="DFW", destination="LAS")
    international = SimpleNamespace(origin="DFW", destination="CUN")
    assert route_departure_date(domestic, now).isoformat() == "2026-12-30"
    assert route_departure_date(international, now).isoformat() == "2027-01-08"
    assert route_departure_date(domestic, now, early_days=30).isoformat() == "2027-01-28"


def test_route_priority_uses_home_tier_observation_frequency_and_bts_recency():
    from types import SimpleNamespace
    now = datetime(2026, 12, 30, tzinfo=UTC)
    home = SimpleNamespace(origin="DFW", destination="LAS", route_kind="candidate", source="BTS T-100 historical through 2026-09", observations=0, last_seen="2026-12-01", id="home")
    recent = SimpleNamespace(origin="LAS", destination="DFW", route_kind="provider_observed", source="frontier_http", observations=8, last_seen="2026-12-29", id="recent")
    stale = SimpleNamespace(origin="MCO", destination="DEN", route_kind="candidate", source="BTS T-100 historical through 2024-02", observations=0, last_seen="2024-02-01", id="stale")
    assert route_priority(home, {"DFW"}, now)[0] < route_priority(recent, {"DFW"}, now)[0]
    assert route_priority(stale, set(), now)[1] > route_priority(home, set(), now)[1]


def test_scanner_persists_daily_request_units_and_stops_at_budget(client):
    from types import SimpleNamespace
    from farewander.provider_pool import Observation
    from farewander.worker import run_once

    class Adapter:
        name = "mock_budget_provider"
        def search(self, query):
            return []
        def request_budget(self, query):
            return 2

    class Pool:
        demo = False
        def __init__(self):
            self.calls = []
            self.sources = [SimpleNamespace(adapter=Adapter(), capabilities=SimpleNamespace(demo=False),
                requests=0, access_blocked=False, retry_at=0, last_failure_code=None)]
        def _blocked(self, source): return False
        def observe(self, query, *, demo):
            self.calls.append(query)
            self.sources[0].requests += 1
            stamp = datetime.now(UTC).isoformat()
            return [Observation("mock_budget_provider", stamp, stamp, [], False, False)], []

    pool = Pool()
    now = datetime(2026, 12, 30, tzinfo=UTC)
    with client.app.state.sessions() as db:
        for destination in ("LAS", "MCO", "DEN"):
            db.add(ObservedRoute(id=f"budget-{destination}", source="operator_supplied",
                route_kind="candidate", origin="DFW", destination=destination,
                first_seen=now.isoformat(), last_seen=now.isoformat(), observations=0, enabled=True))
        db.add(RuntimeSetting(key="schedule", value={"discovery_enabled": True,
            "discovery_budget_per_run": 3, "discovery_daily_budget": 2,
            "discovery_requests_per_minute": 2, "discovery_interactive_reserve_per_minute": 6,
            "discovery_origins": ["DFW"]}, updated_at=now.isoformat()))
        db.commit()
    result = run_once(client.app.state.sessions, now=now, pool=pool)
    assert result["discovery_scanned"] == 1
    assert len(pool.calls) == 1
    with client.app.state.sessions() as db:
        usage = db.get(RuntimeSetting, "discovery_usage").value
        assert usage == {"date": now.date().isoformat(), "request_units": 2,
                         "last_request_at": now.isoformat()}
        assert db.scalar(select(ScanTask).where(ScanTask.state == "queued")) is not None


def test_candidate_and_provider_observation_for_same_route_share_one_scan_task(client):
    from types import SimpleNamespace
    from farewander.provider_pool import Observation

    class Adapter:
        name = "mock_dedup_provider"
        def search(self, query): return []

    class Pool:
        demo = False
        def __init__(self):
            self.calls = []
            self.sources = [SimpleNamespace(adapter=Adapter(),
                capabilities=SimpleNamespace(demo=False, requests_per_minute=12),
                requests=0, access_blocked=False, retry_at=0, last_failure_code=None)]
        def _blocked(self, source): return False
        def observe(self, query, *, demo):
            self.calls.append(query)
            self.sources[0].requests += 1
            stamp = datetime.now(UTC).isoformat()
            return [Observation("mock_dedup_provider", stamp, stamp, [], False, False)], []

    pool = Pool()
    now = datetime(2026, 12, 30, tzinfo=UTC)
    with client.app.state.sessions() as db:
        db.add_all([
            ObservedRoute(id="bts-dfw-las", source="BTS T-100 historical through 2026-09",
                route_kind="candidate", origin="DFW", destination="LAS", first_seen=now.isoformat(),
                last_seen=now.isoformat(), observations=0, enabled=True),
            ObservedRoute(id="observed-dfw-las", source="frontier_http_unofficial",
                route_kind="provider_observed", origin="DFW", destination="LAS", first_seen=now.isoformat(),
                last_seen=now.isoformat(), observations=4, enabled=True),
        ])
        db.commit()
        assert scan_route_candidates(db, pool, {"discovery_enabled": True,
            "discovery_budget_per_run": 6, "discovery_daily_budget": 12,
            "discovery_request_units_per_run": 12, "discovery_origins": ["DFW"]}, now, 30) == 1
        assert len(pool.calls) == 1
        assert db.scalar(select(ScanTask.id).where(ScanTask.origin == "DFW",
                                                   ScanTask.destination == "LAS")) is not None


def test_scan_failure_persists_only_sanitized_provider_diagnostics(client):
    from types import SimpleNamespace

    class Pool:
        demo = False
        source = SimpleNamespace(adapter=SimpleNamespace(name="mock", search=lambda query: []),
            capabilities=SimpleNamespace(demo=False), access_blocked=False, retry_at=0,
            last_failure_code="rate_limited",
            last_diagnostic={"stage": "fare_search", "http_status": 429, "retry_after": "60",
                             "authorization": "must-not-be-saved", "response_bytes": 20})
        sources = [source]

        def _blocked(self, source):
            return False

        def observe(self, query, *, demo):
            return [], ["mock"]

    now = datetime(2026, 12, 29, tzinfo=UTC)
    with client.app.state.sessions() as db:
        db.add(ObservedRoute(id="candidate-dfw-las", source="operator_supplied",
            route_kind="candidate", origin="DFW", destination="LAS", first_seen=now.isoformat(),
            last_seen=now.isoformat(), observations=0, enabled=True))
        assert scan_route_candidates(db, Pool(), {"discovery_enabled": True,
            "discovery_budget_per_run": 1, "discovery_origins": ["DFW"]}, now, 30) == 0
        task = db.query(ScanTask).one()
        assert task.state == "provider_unavailable"
        assert task.last_failure_code == "rate_limited"
        assert task.provider_diagnostic == {"stage": "fare_search", "http_status": 429,
                                            "retry_after": "60", "response_bytes": 20}
