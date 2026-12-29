"""Bounded saved-wish scans. python -m farewander.worker [--once]. Delivery is opt-in."""
import argparse
import json
import os
import time
from dataclasses import replace
from hashlib import sha256
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo
import redis
from sqlalchemy import case, delete, func, select
from .cache import SearchCache
from .bts_route_catalog import fetch_bts_candidates, import_bts_candidates
from .delivery import drain_deliveries, queue_for_wish
from .discord import cipher, drain, schedule, schedule_webhook, trip_message
from .history import record_observation, scope_key, trim_history
from .matching import ranked_trips
from .models import Search, ZONES, WishInput
from .notifications import enqueue, preview
from .runtime_provider import make_provider_pool
from .route_catalog import record_observations
from .storage import (AdminAudit, AlertEvent, DiscordChannel, DiscordWebhook, ObservedRoute, RuntimeSetting, ScanRun,
                      ScanTask, Session, Wish, WorkerState, make_database)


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


def scan_route_candidates(db, pool, schedule_config, now, history_days, provider_enabled=True):
    """Run a small rotating candidate queue only after explicit owner enablement."""
    if not provider_enabled or not schedule_config.get("discovery_enabled", False) or pool.demo:
        return 0
    budget = min(6, max(0, int(schedule_config.get("discovery_budget_per_run", 0))))
    if not budget:
        return 0
    horizon = min(60, max(1, int(schedule_config.get("discovery_horizon_days", 14))))
    source = next((item for item in pool.sources if not item.capabilities.demo
                   and hasattr(item.adapter, "search")), None)
    if source is None:
        return 0
    adapter = source.adapter
    pending = list(db.scalars(select(ScanTask).where(
        ScanTask.source == adapter.name, ScanTask.state == "queued"
    ).order_by(ScanTask.updated_at, ScanTask.id).limit(budget)))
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
            ObservedRoute.enabled.is_(True), ObservedRoute.route_kind == "candidate")
        preferred = schedule_config.get("discovery_origins", [])
        if preferred:
            priorities = case(*[(ObservedRoute.origin == code, index)
                                for index, code in enumerate(preferred)], else_=len(preferred))
            candidates_query = candidates_query.order_by(priorities, ObservedRoute.observations.desc(),
                                                          ObservedRoute.id)
        else:
            candidates_query = candidates_query.order_by(ObservedRoute.observations.desc(),
                                                          ObservedRoute.last_seen.desc(), ObservedRoute.id)
        count = db.scalar(select(func.count(ObservedRoute.id)).where(
            ObservedRoute.enabled.is_(True), ObservedRoute.route_kind == "candidate")) or 0
        if not count:
            return 0
        cursor = db.get(RuntimeSetting, "discovery_cursor", with_for_update=True)
        state = cursor.value if cursor else {"offset": 0, "day_offset": 0}
        offset = int(state.get("offset", 0)) % count
        day_offset = int(state.get("day_offset", 0)) % horizon
        rows = list(db.scalars(candidates_query.offset(offset).limit(budget)))
        next_offset = 0 if offset + len(rows) >= count else offset + len(rows)
        # Route and date cursors advance independently. This prevents the
        # route-batch count from pinning repeated route groups to a subset of
        # the 14 discovery dates.
        next_day = (day_offset + 1) % horizon
        if cursor is None:
            cursor = RuntimeSetting(key="discovery_cursor", value={}, updated_at=now.isoformat())
            db.add(cursor)
        cursor.value = {"offset": next_offset, "day_offset": next_day}
        cursor.updated_at = now.isoformat()
        travel_date = now.date() + timedelta(days=day_offset + 1)
        party = min(9, max(1, int(schedule_config.get("discovery_party", 2))))
        stamp = now.isoformat()
        for route in rows:
            ident = sha256(f"{adapter.name}:{route.origin}:{route.destination}:{travel_date}:{party}".encode()).hexdigest()
            task = db.get(ScanTask, ident, with_for_update=True)
            if task is None:
                task = ScanTask(id=ident, source=adapter.name, origin=route.origin,
                                destination=route.destination, travel_date=travel_date.isoformat(),
                                party=party, state="queued", updated_at=stamp)
                db.add(task)
            elif task.last_checked_at is None or datetime.fromisoformat(task.last_checked_at) < now - timedelta(hours=12):
                task.state, task.updated_at = "queued", stamp
            else:
                continue
            pending.append(task)
        db.commit()
    checked = 0
    for task in pending[:budget]:
        query = Search(origins=[task.origin], destinations=[task.destination],
                       start_date=datetime.fromisoformat(task.travel_date).date(),
                       end_date=datetime.fromisoformat(task.travel_date).date(), trip_type="one_way",
                       party=task.party, fare_mode="mixed", min_stay_hours=0)
        observations, _ = pool.observe(query, demo=False)
        now_check = now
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
        checked += 1
        if checked % 4 == 0:
            trim_history(db, now_check, history_days)
        db.commit()
    return checked


def run_once(sessions, now=None, pool=None, *, scan_id=None, max_wishes=30, history_days=30):
    now = now or datetime.now(UTC)
    scanned = queued = 0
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
        start = (int(now.timestamp()) // interval * max_wishes) % count if count else 0
        upcoming = Wish.payload["search"]["start_date"].as_string()
        priority = case((upcoming >= now.date().isoformat(), 0), else_=1)
        wishes = list(db.scalars(select(Wish).where(active).order_by(priority, upcoming, Wish.id)
                                 .offset(start).limit(max_wishes)))
        if count > max_wishes and len(wishes) < max_wishes:
            wishes += list(db.scalars(select(Wish).where(active).order_by(priority, upcoming, Wish.id)
                                      .limit(max_wishes - len(wishes))))
        matches = {}
        recorded = set()
        for source in pool.sources:
            if not source.capabilities.demo:
                if hasattr(source.capabilities, "requests_per_minute"):
                    source.capabilities = replace(
                        source.capabilities,
                        requests_per_minute=int(app_settings.get("provider_requests_per_minute",
                                                                 source.capabilities.requests_per_minute)),
                        ttl_seconds=int(app_settings.get("provider_cache_ttl_seconds",
                                                         source.capabilities.ttl_seconds)))
                source.cooldown_seconds = int(app_settings.get("provider_failure_cooldown_seconds", 300))
        for wish in wishes:
            parsed = WishInput.model_validate(wish.payload)
            scanned += 1
            query = parsed.search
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
                                        state="queued", updated_at=stamp)
                        db.add(task)
                    else:
                        task.state, task.updated_at = "queued", stamp
                    task_rows[(origin, destination, day)] = task
                if task_rows:
                    db.commit()
                observations, _ = pool.observe(query, demo=pool.demo) if provider_enabled else ([], ["provider_disabled"])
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
        discovery_scanned = scan_route_candidates(db, pool, schedule_config, now, history_days, provider_enabled)
        trim_history(db, now, history_days)
        sent = drain(db, now) if channels.get("discord", False) else 0
        sent += drain_deliveries(db, now)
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    _, sessions = make_database()
    redis_url = os.getenv("REDIS_URL")
    cache = SearchCache(redis_url)
    blocking_redis = blocking_redis_client(redis_url)
    pool, _, _ = make_provider_pool(cache)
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
