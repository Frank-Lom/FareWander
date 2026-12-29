"""Bounded saved-wish scans. python -m farewander.worker [--once]. Delivery is opt-in."""
import argparse
import json
import os
import re
import time
from threading import Thread
from dataclasses import replace
from hashlib import sha256
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo
import redis
from sqlalchemy import case, delete, func, select
from .cache import SearchCache
from .bts_route_catalog import fetch_bts_candidates, import_bts_candidates
from .delivery import drain_deliveries, queue_for_wish
from .discord import cipher, drain, expire_and_trim, schedule, schedule_webhook, trip_message
from .history import record_observation, scope_key, trim_history
from .matching import ranked_trips
from .models import Search, ZONES, WishInput
from .notifications import enqueue, preview
from .runtime_provider import make_provider_pool
from .route_catalog import record_observations
from .storage import (AdminAudit, AlertEvent, DiscordChannel, DiscordWebhook, ObservedRoute, RuntimeSetting, ScanRun,
                      ScanTask, Session, Wish, WorkerState, make_database)


# GoWild standard windows are based on local departure date. This list is
# deliberately explicit: US territories remain in the domestic tier.
INTERNATIONAL_AIRPORTS = frozenset({
    "ANU", "AUA", "BGI", "CUN", "GUA", "MBJ", "NAS", "PLS", "POP", "POS",
    "PUJ", "PVR", "SAL", "SAP", "SDQ", "SJD", "SJO", "SXM",
})


def route_priority(route, preferred, now):
    """Home outbound, home return, recently observed, then historical candidates."""
    if route.origin in preferred:
        tier = 0
    elif route.destination in preferred:
        tier = 1
    elif route.route_kind == "provider_observed":
        tier = 2
    else:
        tier = 3
    recency = 0
    match = re.search(r"through (\d{4})-(\d{2})", route.source or "")
    if match:
        year, month = map(int, match.groups())
        recency = max(0, (now.year - year) * 12 + now.month - month)
    try:
        last_seen_order = -datetime.fromisoformat(route.last_seen).timestamp()
    except (TypeError, ValueError, OSError):
        last_seen_order = 0
    # BTS frequency isn't in the retained source table. Provider observation
    # frequency is reliable and used within each tier; BTS period freshness
    # avoids treating old historical evidence as equally current.
    return (tier, recency, -int(route.observations or 0), last_seen_order, route.id)


def route_departure_date(route, now, early_days=None):
    """Return the relevant standard window date in the route's origin timezone."""
    zone = ZoneInfo(ZONES.get(route.origin, "UTC"))
    local_today = now.astimezone(zone).date()
    international = route.origin in INTERNATIONAL_AIRPORTS or route.destination in INTERNATIONAL_AIRPORTS
    return local_today + timedelta(days=(early_days if early_days else (10 if international else 1)))


def route_tier(route, preferred):
    if route.origin in preferred:
        return "home"
    if route.destination in preferred:
        return "return"
    return "recent" if route.route_kind == "provider_observed" else "general"


def blocking_redis_client(url):
    """Give BLPOP a read timeout longer than its blocking timeout."""
    return redis.Redis.from_url(url, socket_connect_timeout=0.3, socket_timeout=35) if url else None


def refresh_bts_catalog(db, schedule_config, now):
    """Refresh historical route candidates at most once per configured window."""
    days = min(90, max(14, int(schedule_config.get("discovery_catalog_refresh_days", 30))))
    row = db.get(RuntimeSetting, "route_catalog_refresh", with_for_update=True)
    state = dict(row.value) if row else {}
    if state.get("refreshed_at"):
        try:
            if datetime.fromisoformat(state["refreshed_at"]) > now - timedelta(days=days):
                return 0
        except (TypeError, ValueError):
            pass
    if state.get("last_attempt_at"):
        try:
            if state.get("status") == "error" and datetime.fromisoformat(
                    state["last_attempt_at"]) > now - timedelta(hours=24):
                return 0
        except (TypeError, ValueError):
            pass
    try:
        routes = fetch_bts_candidates()
        count = import_bts_candidates(db, routes, refreshed_at=now)
        return count
    except Exception as exc:
        stamp = now.isoformat()
        state.update({"source": "US DOT BTS TranStats T-100 Segment", "status": "error",
                      "route_kind": "historical_candidate", "last_attempt_at": stamp,
                      "error_type": type(exc).__name__})
        if row is None:
            row = RuntimeSetting(key="route_catalog_refresh", value=state, updated_at=stamp)
            db.add(row)
        else:
            row.value, row.updated_at = state, stamp
        db.commit()
        return 0


def provider_diagnostic(source):
    """Return only provider adapter's already-sanitized diagnostic fields."""
    diagnostic = getattr(source, "last_diagnostic", None) or {}
    allowed = ("stage", "http_status", "retry_after", "content_type", "response_bytes",
               "missing_fields", "partial_coverage", "malformed_itineraries", "partial_fields")
    safe = {}
    for key in allowed:
        value = diagnostic.get(key)
        if isinstance(value, str):
            safe[key] = value[:128]
        elif isinstance(value, int) and not isinstance(value, bool):
            safe[key] = value
        elif isinstance(value, bool):
            safe[key] = value
        elif isinstance(value, list):
            safe[key] = [str(item)[:80] for item in value[:16] if isinstance(item, str)]
    return safe or None


def query_fully_cached(pool, query):
    """Allow a scheduled wish to consume cached results without request budget."""
    cache = getattr(pool, "cache", None)
    if cache is None or not hasattr(pool, "coverage"):
        return False
    coverage = pool.coverage(query)
    now = datetime.now(UTC)
    relevant = [source for source in pool.sources if not source.capabilities.demo]
    if not relevant:
        return False
    for source in relevant:
        key = "farewander:quotes:v1:" + sha256(
            (source.adapter.name + ":" + coverage).encode()).hexdigest()
        cached = cache.get(key)
        if not cached:
            return False
        try:
            if datetime.fromisoformat(cached["expires_at"]) <= now:
                return False
        except (KeyError, TypeError, ValueError):
            return False
    return True


def scan_route_candidates(db, pool, schedule_config, now, history_days, provider_enabled=True,
                          run_budget_units=None):
    """Spend a small persisted budget on booking-window and user-priority work."""
    if not provider_enabled or not schedule_config.get("discovery_enabled", False) or pool.demo:
        return 0
    budget = min(6, max(0, int(schedule_config.get("discovery_budget_per_run", 0))))
    if not budget:
        return 0
    source = next((item for item in pool.sources if not item.capabilities.demo
                   and hasattr(item.adapter, "search")), None)
    if source is None:
        return 0
    adapter = source.adapter
    usage = db.get(RuntimeSetting, "discovery_usage", with_for_update=True)
    usage_state = dict(usage.value) if usage else {}
    today = now.date().isoformat()
    if usage_state.get("date") != today:
        usage_state = {"date": today, "request_units": 0}
    daily_limit = min(120, max(0, int(schedule_config.get("discovery_daily_budget", 12))))
    daily_remaining = max(0, daily_limit - int(usage_state.get("request_units", 0)))
    run_remaining = (min(120, max(0, int(schedule_config.get("discovery_request_units_per_run", 12))))
                     if run_budget_units is None else max(0, int(run_budget_units)))
    budget = min(budget, daily_remaining)
    if not budget or not run_remaining:
        return 0
    preferred = set(schedule_config.get("discovery_origins", []))
    pending = list(db.scalars(select(ScanTask).where(
        ScanTask.source == adapter.name, ScanTask.state == "queued"
    ).order_by(ScanTask.updated_at, ScanTask.id).limit(512)))
    tier_order = {"wish": 0, "home": 1, "return": 2, "recent": 3, "general": 4, "early": 5}
    pending.sort(key=lambda task: (tier_order.get(task.priority_tier, 4),
                                   task.updated_at, task.travel_date, task.id))
    if pool._blocked(source):
        for task in pending:
            task.state, task.last_failure_code = "provider_unavailable", source.last_failure_code
            task.provider_diagnostic, task.last_checked_at = provider_diagnostic(source), now.isoformat()
            task.updated_at = now.isoformat()
        if pending:
            db.commit()
        return 0
    if not pending:
        candidates_query = select(ObservedRoute).where(
            ObservedRoute.enabled.is_(True),
            ObservedRoute.route_kind.in_(("candidate", "provider_observed")))
        catalog_rows = list(db.scalars(candidates_query))
        if not catalog_rows:
            return 0
        # A provider observation and a BTS candidate can describe the same
        # direction. Keep the strongest row for ordering, then create one task
        # per route/date/party so a cached duplicate cannot occupy a run slot.
        unique_routes = {}
        for route in catalog_rows:
            key = (route.origin, route.destination)
            current = unique_routes.get(key)
            if current is None or route_priority(route, preferred, now) < route_priority(current, preferred, now):
                unique_routes[key] = route
        routes = list(unique_routes.values())
        routes.sort(key=lambda route: route_priority(route, preferred, now))
        cursor = db.get(RuntimeSetting, "discovery_cursor", with_for_update=True)
        state = dict(cursor.value) if cursor else {"tier_offsets": {}, "fallback": 0, "runs": 0}
        run_number = int(state.get("runs", 0)) + 1
        early_every = min(30, max(1, int(schedule_config.get("discovery_early_every_runs", 4))))
        early_days = min(180, max(0, int(schedule_config.get("discovery_early_booking_days", 30))))
        tier_offsets = dict(state.get("tier_offsets", {}))
        grouped = {tier: [route for route in routes if route_tier(route, preferred) == tier]
                   for tier in ("home", "return", "recent", "general")}
        # Keep active home opportunities present every scan while rotating
        # through each tier independently. Unused tier slots spill downward.
        quotas = {"home": min(2, budget), "return": 1, "recent": 1, "general": budget}
        rows, selected_ids = [], set()
        for tier in ("home", "return", "recent", "general"):
            group = grouped[tier]
            if not group:
                continue
            start = int(tier_offsets.get(tier, 0)) % len(group)
            quota = min(quotas[tier], budget - len(rows))
            take = 0
            while take < quota and len(rows) < budget:
                route = group[(start + take) % len(group)]
                if route.id not in selected_ids:
                    rows.append(route)
                    selected_ids.add(route.id)
                take += 1
            tier_offsets[tier] = (start + max(1, take)) % len(group)
        if len(rows) < budget:
            fallback = int(state.get("fallback", 0)) % len(routes)
            for step in range(len(routes)):
                route = routes[(fallback + step) % len(routes)]
                if route.id not in selected_ids:
                    rows.append(route)
                    selected_ids.add(route.id)
                    if len(rows) >= budget:
                        break
            state["fallback"] = (fallback + max(1, len(rows))) % len(routes)
        if cursor is None:
            cursor = RuntimeSetting(key="discovery_cursor", value={}, updated_at=now.isoformat())
            db.add(cursor)
        cursor.value = {"tier_offsets": tier_offsets, "fallback": state.get("fallback", 0), "runs": run_number}
        cursor.updated_at = now.isoformat()
        party = min(9, max(1, int(schedule_config.get("discovery_party", 2))))
        stamp = now.isoformat()
        standard_rows = rows[:budget]
        early_rows = []
        if early_days and run_number % early_every == 0 and len(rows) > 0:
            early_rows = [rows[-1]]
            standard_rows = rows[:-1]
        for route in standard_rows:
            travel_date = route_departure_date(route, now)
            ident = sha256(f"{adapter.name}:{route.origin}:{route.destination}:{travel_date}:{party}".encode()).hexdigest()
            task = db.get(ScanTask, ident, with_for_update=True)
            if task is None:
                task = ScanTask(id=ident, source=adapter.name, origin=route.origin,
                                destination=route.destination, travel_date=travel_date.isoformat(),
                                party=party, priority_tier=route_tier(route, preferred),
                                state="queued", updated_at=stamp)
                db.add(task)
            elif task.last_checked_at is None or datetime.fromisoformat(task.last_checked_at) < now - timedelta(hours=12):
                task.state, task.updated_at, task.priority_tier = "queued", stamp, route_tier(route, preferred)
            else:
                continue
            pending.append(task)
        for route in early_rows:
            travel_date = route_departure_date(route, now, early_days)
            ident = sha256(f"{adapter.name}:{route.origin}:{route.destination}:{travel_date}:{party}".encode()).hexdigest()
            task = db.get(ScanTask, ident, with_for_update=True)
            if task is None:
                task = ScanTask(id=ident, source=adapter.name, origin=route.origin,
                                destination=route.destination, travel_date=travel_date.isoformat(),
                                party=party, priority_tier="early", state="queued", updated_at=stamp)
                db.add(task)
            elif task.last_checked_at is None or datetime.fromisoformat(task.last_checked_at) < now - timedelta(hours=12):
                task.state, task.updated_at, task.priority_tier = "queued", stamp, "early"
            else:
                continue
            pending.append(task)
        db.commit()
    checked = 0
    # Scanner traffic has its own small rate cap. The Redis window remains the
    # same hard provider bucket used by interactive traffic, with capacity kept
    # aside so this background loop cannot consume the full operator limit.
    global_rpm = int(getattr(source.capabilities, "requests_per_minute", 12))
    reserve = min(global_rpm, max(1, int(schedule_config.get("discovery_interactive_reserve_per_minute", 6))))
    configured_scan_rpm = min(12, max(0, int(schedule_config.get("discovery_requests_per_minute", 2))))
    scan_rpm = min(configured_scan_rpm, max(0, global_rpm - reserve))
    if scan_rpm <= 0:
        return 0
    original_capabilities = source.capabilities
    original_rpm = getattr(original_capabilities, "requests_per_minute", global_rpm)
    mutable_capabilities = False
    try:
        source.capabilities = replace(original_capabilities, requests_per_minute=scan_rpm)
    except TypeError:
        # Small offline test doubles can expose a mutable namespace instead of
        # the production frozen Capabilities dataclass.
        source.capabilities.requests_per_minute = scan_rpm
        mutable_capabilities = True
    for task in pending[:budget]:
        query = Search(origins=[task.origin], destinations=[task.destination],
                       start_date=datetime.fromisoformat(task.travel_date).date(),
                       end_date=datetime.fromisoformat(task.travel_date).date(), trip_type="one_way",
                       party=task.party, fare_mode="mixed", min_stay_hours=0,
                       max_stops=min(2, max(0, int(schedule_config.get("discovery_max_stops", 1)))))
        request_cost = adapter.request_budget(query) if hasattr(adapter, "request_budget") else 1
        if request_cost > max(0, daily_limit - int(usage_state.get("request_units", 0))):
            break
        if request_cost > run_remaining:
            break
        request_count_before = getattr(source, "requests", 0)
        observations, _ = pool.observe(query, demo=False)
        now_check = now
        used = max(0, getattr(source, "requests", 0) - request_count_before) * max(1, request_cost)
        if used:
            usage_state["request_units"] = int(usage_state.get("request_units", 0)) + used
            run_remaining = max(0, run_remaining - used)
            usage_state.update({"date": today, "last_request_at": now.isoformat()})
            if usage is None:
                usage = RuntimeSetting(key="discovery_usage", value=usage_state, updated_at=now.isoformat())
                db.add(usage)
            else:
                usage.value, usage.updated_at = usage_state, now.isoformat()
        if not observations:
            if source.last_failure_code == "budget_exhausted":
                task.state, task.updated_at = "queued", now_check.isoformat()
                task.last_failure_code = source.last_failure_code
                task.provider_diagnostic = provider_diagnostic(source)
                db.commit()
                break
            task.state, task.last_checked_at = "provider_unavailable", now_check.isoformat()
            task.last_failure_code = source.last_failure_code
            task.provider_diagnostic = provider_diagnostic(source)
            task.updated_at = now_check.isoformat()
            db.commit()
            if source.access_blocked or source.retry_at > time.monotonic():
                break
            continue
        match = any(segment.origin == task.origin and segment.destination == task.destination and
                    segment.departure.astimezone(ZoneInfo(ZONES.get(task.origin, "UTC"))).date() ==
                    datetime.fromisoformat(task.travel_date).date()
                    for observation in observations for quote in observation.quotes for segment in quote.segments)
        task.state = ("cached" if all(observation.cached for observation in observations) else
                      "observed" if match else
                      "empty" if all(observation.complete for observation in observations) else "checked_partial")
        task.last_checked_at, task.updated_at = now_check.isoformat(), now_check.isoformat()
        task.last_failure_code, task.provider_diagnostic = None, None
        for observation in observations:
            record_observations(db, [observation])
            record_observation(db, query, observation)
            if any(quote.fare_mode == "pass" and quote.confidence == "provider_observed"
                   for quote in observation.quotes):
                # Queue nearby return dates first. One-way mixed searches admit
                # GoWild, Discount Den and Standard returns when the worker
                # picks these route/date tasks up on a later cycle.
                stay_nights = schedule_config.get("discovery_return_nights", [1, 2])
                for nights in sorted({min(14, max(1, int(value))) for value in stay_nights}):
                    for quote in observation.quotes:
                        if quote.fare_mode != "pass" or not quote.segments:
                            continue
                        outbound = quote.segments[0]
                        local_departure = outbound.departure.astimezone(
                            ZoneInfo(ZONES.get(outbound.origin, "UTC"))).date()
                        return_date = local_departure + timedelta(days=nights)
                        return_id = sha256(
                            f"{adapter.name}:{outbound.destination}:{outbound.origin}:{return_date}:{task.party}".encode()
                        ).hexdigest()
                        if db.get(ScanTask, return_id) is None:
                            db.add(ScanTask(id=return_id, source=adapter.name,
                                            origin=outbound.destination, destination=outbound.origin,
                                            travel_date=return_date.isoformat(), party=task.party,
                                            priority_tier="return",
                                            state="queued", updated_at=now.isoformat()))
        checked += 1
        if checked % 4 == 0:
            trim_history(db, now_check, history_days)
        db.commit()
    if usage is not None:
        usage.value, usage.updated_at = usage_state, now.isoformat()
    db.commit()
    if mutable_capabilities:
        source.capabilities.requests_per_minute = original_rpm
    else:
        source.capabilities = original_capabilities
    return checked


def run_once(sessions, now=None, pool=None, *, scan_id=None, max_wishes=30, history_days=30):
    now = now or datetime.now(UTC)
    scanned = queued = sent = 0
    discovery_scanned = 0
    with sessions() as db:
        if pool is None:
            pool, _, _ = make_provider_pool(SearchCache(os.getenv("REDIS_URL")))
        run = db.get(ScanRun, scan_id, with_for_update=True) if scan_id else None
        if run:
            run.status, run.started_at = "running", now.isoformat()
        worker = db.get(WorkerState, "main", with_for_update=True)
        if worker:
            worker.heartbeat_at, worker.status = now.isoformat(), "running"
        else:
            worker = WorkerState(id="main", started_at=now.isoformat(), heartbeat_at=now.isoformat(),
                                 last_success_at=None, status="running")
            db.add(worker)
        settings_row = db.get(RuntimeSetting, "schedule")
        schedule_config = settings_row.value if settings_row else {}
        app_settings_row = db.get(RuntimeSetting, "application_settings")
        app_settings = app_settings_row.value if app_settings_row else {}
        provider_enabled = bool(app_settings.get("provider_enabled", True))
        max_wishes = min(30, max(1, int(schedule_config.get("max_wishes_per_run", max_wishes))))
        history_days = min(90, max(1, int(schedule_config.get(
            "history_days", os.getenv("FARE_HISTORY_DAYS", str(history_days))))))
        history_days = min(history_days, int(app_settings.get("observation_retention_days", history_days)))
        audit_days = min(365, max(1, int(schedule_config.get("audit_days", 90))))
        channels_row = db.get(RuntimeSetting, "notification_channels")
        channels = channels_row.value if channels_row else {}
        usage_row = db.get(RuntimeSetting, "discovery_usage", with_for_update=True)
        usage_state = dict(usage_row.value) if usage_row else {}
        if usage_state.get("date") != now.date().isoformat():
            usage_state = {"date": now.date().isoformat(), "request_units": 0}
        daily_units_left = max(0, int(schedule_config.get("discovery_daily_budget", 12)) -
                               int(usage_state.get("request_units", 0)))
        run_units_left = min(120, max(0, int(schedule_config.get("discovery_request_units_per_run", 12))))
        if (schedule_config.get("discovery_enabled", False)
                and schedule_config.get("discovery_catalog_auto_update", False) and not pool.demo):
            refresh_bts_catalog(db, schedule_config, now)
        db.execute(delete(Session).where(Session.expires < int(now.timestamp())))
        db.execute(delete(AlertEvent).where(AlertEvent.created_at < (now - timedelta(days=30)).isoformat()))
        db.execute(delete(ScanTask).where(ScanTask.updated_at < (now - timedelta(days=90)).isoformat()))
        db.execute(delete(AdminAudit).where(
            AdminAudit.created_at < (now - timedelta(days=audit_days)).isoformat()))
        db.commit()
        # Only opted-in wishes are eligible for scheduled scans. Rotation among
        # this bounded set avoids spending provider budget on dormant saves.
        active = Wish.payload["alerts"]["enabled"].as_boolean().is_(True)
        count = db.scalar(select(func.count(Wish.id)).where(active))
        interval = min(86400, max(300, int(schedule_config.get("interval_seconds", 43200))))
        wish_limit = min(count or 0, max_wishes)
        start = (int(now.timestamp()) // interval) % count if count else 0
        upcoming = Wish.payload["search"]["start_date"].as_string()
        priority = case((upcoming >= now.date().isoformat(), 0), else_=1)
        wishes = list(db.scalars(select(Wish).where(active).order_by(priority, upcoming, Wish.id)
                                 .offset(start).limit(wish_limit)))
        if len(wishes) < wish_limit:
            wishes += list(db.scalars(select(Wish).where(active).order_by(priority, upcoming, Wish.id)
                                      .limit(wish_limit - len(wishes))))
        matches = {}
        recorded = set()
        for source in pool.sources:
            if not source.capabilities.demo:
                if hasattr(source.capabilities, "requests_per_minute"):
                    rpm = int(app_settings.get("provider_requests_per_minute",
                                               source.capabilities.requests_per_minute))
                    ttl = int(app_settings.get("provider_cache_ttl_seconds",
                                               getattr(source.capabilities, "ttl_seconds", 1800)))
                    try:
                        source.capabilities = replace(source.capabilities,
                                                      requests_per_minute=rpm, ttl_seconds=ttl)
                    except TypeError:
                        source.capabilities.requests_per_minute = rpm
                        source.capabilities.ttl_seconds = ttl
                source.cooldown_seconds = int(app_settings.get("provider_failure_cooldown_seconds", 300))
        for wish in wishes:
            parsed = WishInput.model_validate(wish.payload)
            scanned += 1
            query = parsed.search
            if parsed.watch_mode == "rolling":
                zone = ZoneInfo(ZONES.get(query.origins[0], "UTC")) if query.origins else ZoneInfo("UTC")
                rolling_start = now.astimezone(zone).date()
                shift = rolling_start - query.start_date
                query = query.model_copy(update={
                    "start_date": rolling_start,
                    "end_date": rolling_start + timedelta(days=parsed.rolling_days - 1),
                    "return_end_date": (query.return_end_date + shift) if query.return_end_date else None,
                })
            key = query.model_dump_json()
            if key not in matches:
                adapter = next((source.adapter for source in pool.sources
                                if hasattr(source.adapter, "plan") and source.capabilities.demo == pool.demo), None)
                planned = adapter.plan(query) if adapter and provider_enabled else []
                stamp = datetime.now(UTC).isoformat()
                task_rows = {}
                for origin, destination, day in planned:
                    task_id = sha256(f"{adapter.name}:{origin}:{destination}:{day}:{query.party}".encode()).hexdigest()
                    task = db.get(ScanTask, task_id, with_for_update=True)
                    if task is None:
                        task = ScanTask(id=task_id, source=adapter.name, origin=origin,
                                        destination=destination, travel_date=day.isoformat(), party=query.party,
                                        priority_tier="wish", state="queued", updated_at=stamp)
                        db.add(task)
                    else:
                        task.state, task.updated_at, task.priority_tier = "queued", stamp, "wish"
                    task_rows[(origin, destination, day)] = task
                if task_rows:
                    db.commit()
                live_sources = [source for source in pool.sources if not source.capabilities.demo]
                costs = {source.adapter.name: (source.adapter.request_budget(query)
                         if hasattr(source.adapter, "request_budget") else 1) for source in live_sources}
                request_cost = sum(costs.values())
                fully_cached = query_fully_cached(pool, query)
                budget_blocked = (provider_enabled and not fully_cached and
                                  request_cost > min(run_units_left, daily_units_left))
                if budget_blocked:
                    diagnostic = {"stage": "request_budget", "http_status": None,
                                  "retry_after": None, "missing_fields": []}
                    for task in task_rows.values():
                        task.state, task.last_failure_code = "queued", "budget_exhausted"
                        task.provider_diagnostic, task.updated_at = diagnostic, datetime.now(UTC).isoformat()
                    db.commit()
                    matches[key] = []
                    continue
                requests_before = {source.adapter.name: getattr(source, "requests", 0)
                                   for source in live_sources}
                observations, _ = pool.observe(query, demo=pool.demo) if provider_enabled else ([], ["provider_disabled"])
                used_units = sum(max(0, getattr(source, "requests", 0) - requests_before[source.adapter.name])
                                 * max(1, costs[source.adapter.name]) for source in live_sources)
                if used_units:
                    run_units_left = max(0, run_units_left - used_units)
                    usage_state["request_units"] = int(usage_state.get("request_units", 0)) + used_units
                    usage_state["last_request_at"] = now.isoformat()
                    if usage_row is None:
                        usage_row = RuntimeSetting(key="discovery_usage", value=usage_state,
                                                   updated_at=now.isoformat())
                        db.add(usage_row)
                    else:
                        usage_row.value, usage_row.updated_at = usage_state, now.isoformat()
                if task_rows:
                    unavailable = not observations
                    for (origin, destination, day), task in task_rows.items():
                        task.last_checked_at = stamp
                        task.updated_at = datetime.now(UTC).isoformat()
                        if unavailable:
                            task.state = "provider_unavailable"
                        else:
                            has_match = any(
                                segment.origin == origin and segment.destination == destination and
                                segment.departure.astimezone(ZoneInfo(ZONES.get(origin, "UTC"))).date() == day
                                for observation in observations for quote in observation.quotes
                                for segment in quote.segments
                            )
                            task.state = ("cached" if all(obs.cached for obs in observations) else
                                          "observed" if has_match else
                                          "empty" if all(obs.complete for obs in observations) else "checked_partial")
                    db.commit()
                for observation in observations:
                    snapshot = (scope_key(query), observation.source)
                    if snapshot not in recorded:
                        record_observation(db, query, observation)
                        recorded.add(snapshot)
                        if len(recorded) % 4 == 0:
                            trim_history(db, now, history_days)
                matches[key], _ = ranked_trips(query, [q for obs in observations for q in obs.quotes],
                                               limit=3, known_price_only=True)
            for trip in matches[key]:
                if enqueue(db, wish, trip, now):
                    queued += 1
                    if channels.get("discord", False) and parsed.alerts.discord and cipher() is not None:
                        selected = parsed.alerts.discord_webhook_ids
                        endpoints_query = select(DiscordWebhook).where(
                            DiscordWebhook.user_id == wish.user_id, DiscordWebhook.enabled.is_(True))
                        if selected:
                            endpoints_query = endpoints_query.where(DiscordWebhook.id.in_(selected))
                        endpoints = list(db.scalars(endpoints_query.order_by(DiscordWebhook.id)))
                        for endpoint in endpoints:
                            schedule_webhook(db, endpoint, now, trip_message(preview(trip)), wish_id=wish.id,
                                             ident=f"{wish.id}:{trip.id}:{trip.total_cents}:{endpoint.id}")
                        if not endpoints and not selected:
                            channel = db.get(DiscordChannel, wish.user_id, with_for_update=True)
                            if channel:
                                schedule(db, channel, now, trip_message(preview(trip)), wish_id=wish.id,
                                         ident=f"{wish.id}:{trip.id}:{trip.total_cents}")
                    queued += queue_for_wish(db, wish, trip, now, channels)
        discovery_scanned = scan_route_candidates(db, pool, schedule_config, now, history_days,
                                                   provider_enabled, run_budget_units=run_units_left)
        trim_history(db, now, history_days)
        finished = datetime.now(UTC).isoformat()
        if run:
            run.status, run.finished_at = "succeeded", finished
            run.scanned, run.queued, run.sent = scanned, queued, sent
        worker.heartbeat_at, worker.last_success_at, worker.status = finished, finished, "healthy"
        db.execute(delete(ScanRun).where(ScanRun.requested_at < (now - timedelta(days=30)).isoformat()))
        db.commit()
    return {"event": "scheduled_scan", "demo": pool.demo if pool else True,
            "scanned": scanned, "discovery_scanned": discovery_scanned,
            "queued": queued, "sent": sent}


def deliver_notifications_once(sessions, now=None):
    """Drain notification queues without constructing or running a flight scan."""
    now = now or datetime.now(UTC)
    with sessions() as db:
        channels_row = db.get(RuntimeSetting, "notification_channels")
        channels = channels_row.value if channels_row else {}
        if channels.get("discord", False):
            sent = drain(db, now)
        else:
            expire_and_trim(db, now)
            sent = 0
        sent += drain_deliveries(db, now)
        return sent


def notification_loop(sessions, redis_url):
    """Deliver pending notifications promptly, with bounded polling fallback."""
    queue = blocking_redis_client(redis_url)
    while True:
        try:
            sent = deliver_notifications_once(sessions)
            if sent:
                print(json.dumps({"event": "notifications_delivered", "sent": sent}), flush=True)
        except Exception as exc:
            print(json.dumps({"event": "notification_delivery_failed",
                              "error_type": type(exc).__name__}), flush=True)
        if queue:
            try:
                queue.blpop("farewander:notification:requests", timeout=5)
                continue
            except redis.RedisError:
                queue = None
        time.sleep(5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    _, sessions = make_database()
    redis_url = os.getenv("REDIS_URL")
    cache = SearchCache(redis_url)
    blocking_redis = blocking_redis_client(redis_url)
    pool, _, _ = make_provider_pool(cache)
    Thread(target=notification_loop, args=(sessions, redis_url),
           name="farewander-notifications", daemon=True).start()
    failures = 0
    next_scan = time.monotonic()
    while True:
        requested_id = None
        stage = "queue_check"
        try:
            with sessions() as db:
                requested = db.scalar(select(ScanRun).where(ScanRun.status == "queued")
                                      .order_by(ScanRun.requested_at).limit(1))
                if requested:
                    requested_id = requested.id
            now_mono = time.monotonic()
            if requested_id is None and now_mono < next_scan:
                stage = "wait_for_request"
                remaining = max(1, int(next_scan - now_mono))
                if blocking_redis:
                    blocking_redis.blpop("farewander:scan:requests", timeout=min(30, remaining))
                else:
                    time.sleep(min(30, remaining))
                with sessions() as db:
                    requested = db.scalar(select(ScanRun).where(ScanRun.status == "queued")
                                          .order_by(ScanRun.requested_at).limit(1))
                    if requested:
                        requested_id = requested.id
                    worker = db.get(WorkerState, "main", with_for_update=True)
                    if worker:
                        worker.heartbeat_at = datetime.now(UTC).isoformat()
                        db.commit()
                if requested_id is None and time.monotonic() < next_scan:
                    continue
            if requested_id is None:
                stage = "create_scan"
                timestamp = datetime.now(UTC).isoformat()
                ident = os.urandom(16).hex()
                with sessions() as db:
                    db.add(ScanRun(id=ident, origin="scheduled", status="queued", requested_at=timestamp,
                                   scanned=0, queued=0, sent=0))
                    db.commit()
                requested_id = ident
            stage = "run_scan"
            result = run_once(sessions, pool=pool, scan_id=requested_id)
            print(json.dumps(result), flush=True)
            failures = 0
            stage = "read_schedule"
            with sessions() as db:
                settings = db.get(RuntimeSetting, "schedule")
                interval = int((settings.value if settings else {}).get("interval_seconds", 43200))
                interval = min(86400, max(300, interval))
                next_scan = time.monotonic() + interval
                worker = db.get(WorkerState, "main", with_for_update=True)
                if worker:
                    worker.next_scan_at = (datetime.now(UTC) + timedelta(seconds=interval)).isoformat()
                    db.commit()
        except Exception as exc:
            if requested_id:
                try:
                    with sessions() as db:
                        run = db.get(ScanRun, requested_id, with_for_update=True)
                        if run:
                            run.status, run.finished_at, run.error_type = "failed", datetime.now(UTC).isoformat(), "ScanError"
                        worker = db.get(WorkerState, "main", with_for_update=True)
                        if worker:
                            worker.status, worker.heartbeat_at = "failed", datetime.now(UTC).isoformat()
                        db.commit()
                except Exception:
                    pass
            print(json.dumps({"event": "scheduled_scan_failed", "stage": stage,
                              "error_type": type(exc).__name__, "sent": 0}), flush=True)
            failures += 1
            if args.once:
                raise SystemExit(1) from None
            time.sleep(min(60, 2 ** min(failures, 6)))
        if args.once:
            break


if __name__ == "__main__":
    main()
