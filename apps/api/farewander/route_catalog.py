"""A non-exhaustive route catalog learned only from provider-returned itineraries."""
import hashlib
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError

from .storage import ObservedRoute


def route_id(source, origin, destination):
    return hashlib.sha256(f"{source}:{origin}:{destination}".encode()).hexdigest()


def record_observations(db, observations):
    candidates = {}
    for observation in observations:
        for quote in observation.quotes:
            if quote.confidence != "provider_observed" or not quote.segments:
                continue
            first, last = quote.segments[0], quote.segments[-1]
            if first.origin == last.destination:
                continue
            ident = route_id(observation.source, first.origin, last.destination)
            candidates[ident] = (observation, quote.observed_at.astimezone(UTC).isoformat(), quote)
    if not candidates:
        return
    existing = {row.id: row for row in db.scalars(
        select(ObservedRoute).where(ObservedRoute.id.in_(candidates))) }
    for ident, (observation, seen, quote) in candidates.items():
        row = existing.get(ident)
        if row is None:
            first, last = quote.segments[0], quote.segments[-1]
            db.add(ObservedRoute(id=ident, source=observation.source, origin=first.origin,
                                 destination=last.destination, first_seen=seen, last_seen=seen,
                                 route_kind="provider_observed",
                                 observations=0 if observation.cached else 1, enabled=True))
        elif row.route_kind != "provider_observed":
            row.route_kind, row.last_seen = "provider_observed", seen
            row.source, row.observations = observation.source, 1
        elif seen > row.last_seen:
            row.last_seen = seen
            if not observation.cached:
                row.observations += 1
    try:
        db.commit()
    except IntegrityError:
        # A concurrent first observation can race on the stable route key.
        db.rollback()
        for ident, (observation, seen, _) in candidates.items():
            row = db.get(ObservedRoute, ident)
            if row and seen > row.last_seen:
                row.last_seen = seen
                if not observation.cached:
                    row.observations += 1
        db.commit()


def routes_for_origins(db, origins, *, now=None):
    if not origins:
        return []
    now = now or datetime.now(UTC)
    age_days = min(365, max(1, int(os.getenv("ROUTE_CATALOG_MAX_AGE_DAYS", "90"))))
    cutoff = (now - timedelta(days=age_days)).isoformat()
    return list(db.scalars(select(ObservedRoute).where(
        ObservedRoute.enabled.is_(True), ObservedRoute.origin.in_(origins),
        ((ObservedRoute.route_kind == "candidate") | (ObservedRoute.last_seen >= cutoff)),
    ).order_by(case((ObservedRoute.route_kind == "provider_observed", 0), else_=1),
               ObservedRoute.observations.desc(), ObservedRoute.last_seen.desc(),
               ObservedRoute.destination).limit(200)))


def record_candidates(db, routes, *, now=None):
    """Store operator-supplied route candidates without claiming service or inventory."""
    now = now or datetime.now(UTC)
    stamp = now.isoformat()
    candidates = {
        route_id("operator_candidate", origin, destination): (origin, destination)
        for origin, destination in routes if origin != destination
    }
    existing = {row.id: row for row in db.scalars(
        select(ObservedRoute).where(ObservedRoute.id.in_(candidates))) } if candidates else {}
    for ident, (origin, destination) in candidates.items():
        row = existing.get(ident)
        if row is None:
            db.add(ObservedRoute(id=ident, source="operator_supplied", route_kind="candidate",
                                 origin=origin, destination=destination, first_seen=stamp,
                                 last_seen=stamp, observations=0, enabled=True))
        elif row.route_kind == "candidate":
            row.enabled, row.last_seen = True, stamp
    db.commit()
    return len(candidates)
