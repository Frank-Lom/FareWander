"""Bounded fixture scans. python -m farewander.worker [--once]. Discord delivery is opt-in."""
import argparse
import json
import os
import random
import time
from datetime import UTC, datetime, timedelta
from sqlalchemy import delete, func, select
from .cache import SearchCache
from .discord import cipher, drain, schedule, trip_message
from .history import record_observation, scope_key, trim_history
from .matching import ranked_trips
from .provider_pool import Capabilities, ProviderPool, Source
from .models import WishInput
from .notifications import enqueue, preview
from .providers import FixtureProvider
from .storage import AlertEvent, DiscordChannel, Session, Wish, make_database


def run_once(sessions, now=None, pool=None):
    now = now or datetime.now(UTC)
    scanned = queued = 0
    with sessions() as db:
        db.execute(delete(Session).where(Session.expires < int(now.timestamp())))
        db.execute(delete(AlertEvent).where(AlertEvent.created_at < (now - timedelta(days=30)).isoformat()))
        db.commit()
        # Stable rotation avoids starving wishes beyond the per-run budget.
        count = db.scalar(select(func.count(Wish.id)))
        start = (int(now.timestamp()) // 1800 * 30) % count if count else 0
        wishes = list(db.scalars(select(Wish).order_by(Wish.id).offset(start).limit(30)))
        if count > 30 and len(wishes) < 30:
            wishes += list(db.scalars(select(Wish).order_by(Wish.id).limit(30 - len(wishes))))
        matches = {}
        recorded = set()
        if pool is None:
            pool = ProviderPool(SearchCache(os.getenv("REDIS_URL")), [
                Source(FixtureProvider(), Capabilities(frozenset({"pass", "paid"}), True, 0, 120, True))
            ])
        for wish in wishes:
            parsed = WishInput.model_validate(wish.payload)
            if not parsed.alerts.enabled:
                continue
            scanned += 1
            query = parsed.search
            key = query.model_dump_json()
            if key not in matches:
                observations, _ = pool.observe(query, demo=True)
                for observation in observations:
                    snapshot = (scope_key(query), observation.source)
                    if snapshot not in recorded:
                        record_observation(db, query, observation)
                        recorded.add(snapshot)
                        if len(recorded) % 4 == 0:
                            trim_history(db, now)
                matches[key], _ = ranked_trips(query, [q for obs in observations for q in obs.quotes],
                                               limit=3, known_price_only=True)
            for trip in matches[key]:
                if enqueue(db, wish, trip, now):
                    queued += 1
                    if parsed.alerts.discord and cipher() is not None:
                        channel = db.get(DiscordChannel, wish.user_id, with_for_update=True)
                        if channel:
                            schedule(db, channel, now, trip_message(preview(trip)), wish_id=wish.id,
                                     ident=f"{wish.id}:{trip.id}:{trip.total_cents}")
        trim_history(db, now)
        sent = drain(db, now)
    return {"event": "fixture_scan", "demo": True, "scanned": scanned, "queued": queued, "sent": sent}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    _, sessions = make_database()
    failures = 0
    while True:
        try:
            print(json.dumps(run_once(sessions)), flush=True)
            failures = 0
        except Exception:
            print(json.dumps({"event": "fixture_scan_failed", "sent": 0}), flush=True)
            failures += 1
            if args.once:
                raise SystemExit(1) from None
        if args.once:
            break
        delay = min(7200, 1800 * (2 ** min(failures, 2))) + random.uniform(0, 60)
        deadline = time.monotonic() + delay
        while cipher() is not None and time.monotonic() < deadline:
            time.sleep(min(20, max(0, deadline - time.monotonic())))
            try:
                with sessions() as db:
                    drain(db, datetime.now(UTC))
            except Exception:
                print(json.dumps({"event": "discord_queue_failed"}), flush=True)
        time.sleep(max(0, deadline - time.monotonic()))


if __name__ == "__main__":
    main()
