"""Bounded fixture scans. python -m farewander.worker [--once]. No external delivery."""
import argparse
import json
import random
import time
from datetime import UTC, datetime, timedelta
from sqlalchemy import delete, func, select
from .matching import ranked_trips
from .models import WishInput
from .notifications import enqueue
from .providers import FixtureProvider
from .storage import AlertEvent, Session, Wish, make_database


def run_once(sessions, now=None):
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
        provider = FixtureProvider()
        for wish in wishes:
            parsed = WishInput.model_validate(wish.payload)
            if not parsed.alerts.enabled:
                continue
            scanned += 1
            query = parsed.search
            key = query.model_dump_json()
            if key not in matches:
                matches[key], _ = ranked_trips(query, provider.search(query), limit=3, known_price_only=True)
            for trip in matches[key]:
                queued += int(enqueue(db, wish, trip, now))
    return {"event": "fixture_scan", "demo": True, "scanned": scanned, "queued": queued, "sent": 0}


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
        time.sleep(min(7200, 1800 * (2 ** min(failures, 2))) + random.uniform(0, 60))


if __name__ == "__main__":
    main()
