"""Bounded saved-wish scans. python -m farewander.worker [--once]. Delivery is opt-in."""
import argparse
import json
import os
import time
from hashlib import sha256
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo
import redis
from sqlalchemy import case, delete, func, select
from .cache import SearchCache
from .delivery import drain_deliveries, queue_for_wish
from .discord import cipher, drain, schedule, trip_message
from .history import record_observation, scope_key, trim_history
from .matching import ranked_trips
from .models import ZONES, WishInput
from .notifications import enqueue, preview
from .runtime_provider import make_provider_pool
from .storage import (AdminAudit, AlertEvent, DiscordChannel, RuntimeSetting, ScanRun, ScanTask, Session,
                      Wish, WorkerState, make_database)


def blocking_redis_client(url):
    """Give BLPOP a read timeout longer than its blocking timeout."""
    return redis.Redis.from_url(url, socket_connect_timeout=0.3, socket_timeout=35) if url else None


def run_once(sessions, now=None, pool=None, *, scan_id=None, max_wishes=30, history_days=30):
    now = now or datetime.now(UTC)
    scanned = queued = 0
    with sessions() as db:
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
        max_wishes = min(30, max(1, int(schedule_config.get("max_wishes_per_run", max_wishes))))
        history_days = min(90, max(1, int(schedule_config.get(
            "history_days", os.getenv("FARE_HISTORY_DAYS", str(history_days))))))
        audit_days = min(365, max(1, int(schedule_config.get("audit_days", 90))))
        channels_row = db.get(RuntimeSetting, "notification_channels")
        channels = channels_row.value if channels_row else {}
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
        if pool is None:
            pool, _, _ = make_provider_pool(SearchCache(os.getenv("REDIS_URL")))
        for wish in wishes:
            parsed = WishInput.model_validate(wish.payload)
            scanned += 1
            query = parsed.search
            key = query.model_dump_json()
            if key not in matches:
                adapter = next((source.adapter for source in pool.sources
                                if hasattr(source.adapter, "plan") and source.capabilities.demo == pool.demo), None)
                planned = adapter.plan(query) if adapter else []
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
                observations, _ = pool.observe(query, demo=pool.demo)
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
                        channel = db.get(DiscordChannel, wish.user_id, with_for_update=True)
                        if channel:
                            schedule(db, channel, now, trip_message(preview(trip)), wish_id=wish.id,
                                     ident=f"{wish.id}:{trip.id}:{trip.total_cents}")
                    queued += queue_for_wish(db, wish, trip, now, channels)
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
            "scanned": scanned, "queued": queued, "sent": sent}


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
