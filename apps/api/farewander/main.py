import hashlib
import hmac
import json
import logging
import os
import shutil
import resource
import secrets
import time
from dataclasses import replace
from collections import OrderedDict, deque
from datetime import UTC, datetime, timedelta
from threading import Lock
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from .cache import SearchCache
from .history import history_for
from .admin import (ApplicationSettings, PasswordReset, PROVIDER_CAPABILITIES, ChannelFlagsUpdate, FlagsUpdate, NotificationPreferencesInput,
                    ProviderInput, PushSubscriptionInput, RouteCandidateBatch, RouteCatalogUpdate, ScheduleUpdate, UserUpdate,
                    encrypt_provider_credential, provider_public, runtime_channel_ready, secret_cipher)
from .discord import (DiscordSettings, DiscordWebhookInput, DiscordWebhookUpdate, cipher,
                      protect, schedule, schedule_webhook, trip_message, validate_webhook)
from .delivery import email_ready, push_ready
from .fare_imports import FareModelInput, import_hash, normalize_fare_model
from .matching import ranked_trips
from .models import AIRPORTS, AccountPreferences, Search, SearchResponse, WishInput
from .notifications import preview
from .runtime_provider import make_provider_pool
from .route_catalog import record_candidates, record_observations, routes_for_origins
from .security import Credentials, InitialPassword, LoginCredentials, password_hash, password_valid, token_hash
from .storage import (AccountPreference, AdminAudit, AlertEvent, DeliveryJob, DiscordChannel, DiscordJob, DiscordWebhook, FareChange, FareObservation,
                      NotificationPreference, ObservedRoute, ProviderConfig, PushSubscription, RuntimeSetting, ScanRun, ScanTask,
                      Session, User, Wish, WorkerState, make_database)
from .storage import UserFareImport

logger = logging.getLogger("farewander")


def discord_error_description(diagnostic):
    category = (diagnostic or {}).get("category")
    return {
        "invalid_or_deleted_webhook": "Discord could not find this webhook. Check whether it still exists in the channel.",
        "missing_permissions": "Discord reports missing permissions. Check the channel and webhook permissions.",
        "invalid_payload": "Discord rejected the message format. The message was not delivered.",
        "rate_limited": "Discord is rate limiting this webhook. Wait for the indicated retry interval.",
        "cloudflare_rejection": "Discord's edge rejected the request before webhook validation. Check the User-Agent and retry later.",
        "upstream_forbidden": "Discord refused this request. The response did not identify a specific permission or webhook error.",
        "upstream_server_error": "Discord returned a server error. Try again after the provider recovers.",
        "dns_resolution_failed": "The worker could not resolve Discord's hostname.",
        "tls_failure": "The worker could not establish a verified TLS connection to Discord.",
        "delivery_timeout": "The connection to Discord timed out. Delivery was not retried automatically.",
        "network_failure": "The worker could not connect to Discord. Check outbound network connectivity.",
        "invalid_webhook_format": "The saved destination is not a supported Discord webhook URL.",
    }.get(category, "Discord delivery failed. See the sanitized status details.")


def create_app(database_url=None):
    app = FastAPI(title="FareWander API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    engine, sessions = make_database(database_url)
    app.state.engine, app.state.sessions = engine, sessions
    app.state.cache = SearchCache(os.getenv("REDIS_URL"))
    app.state.providers, app.state.provider, app.state.demo = make_provider_pool(app.state.cache)
    app.state.metrics = {"searches": 0, "errors": 0, "provider_calls": 0, "provider_failures": 0, "last_success": None}
    app.state.started_at = time.time()
    app.state.maintenance = False
    app.state.flags = {"maintenance": False, "calendar_enabled": True}
    buckets, rate_lock = OrderedDict(), Lock()

    def wake_delivery_worker():
        try:
            if app.state.cache.redis:
                app.state.cache.redis.rpush("farewander:notification:requests", "deliver")
        except Exception:
            # The worker also checks pending jobs on a short polling interval.
            pass

    @app.middleware("http")
    async def controls(request: Request, call_next):
        started = time.monotonic()
        if (app.state.maintenance and request.url.path.startswith("/api/")
                and not request.url.path.startswith(("/api/admin/", "/api/health", "/api/ready"))):
            return JSONResponse({"detail": "FareWander is in scheduled maintenance."}, status_code=503,
                                headers={"Retry-After": "300", "Cache-Control": "no-store"})
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            allowed = os.getenv("PUBLIC_ORIGIN", "http://127.0.0.1:3180").rstrip("/")
            if origin and origin != allowed:
                request_id = secrets.token_hex(8)
                logger.info(json.dumps({"event": "request_rejected", "request_id": request_id,
                                        "method": request.method, "path": request.url.path,
                                        "reason": "origin_mismatch"}))
                return JSONResponse({"detail": "Origin not allowed", "request_id": request_id},
                                    status_code=403, headers={"X-Request-ID": request_id,
                                                              "Cache-Control": "no-store"})
            try:
                if int(request.headers.get("content-length", "0")) > 65536:
                    return JSONResponse({"detail": "Request too large"}, status_code=413)
            except ValueError:
                return JSONResponse({"detail": "Invalid content length"}, status_code=400)
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 65536:
                    return JSONResponse({"detail": "Request too large"}, status_code=413)
            request._body = bytes(body)
        # Deliberately ignore untrusted X-Forwarded-For. Single-worker local milestone.
        key = (request.client.host if request.client else "local", "auth" if "/auth/" in request.url.path else "api")
        now = time.monotonic()
        with rate_lock:
            bucket = buckets.setdefault(key, deque())
            while bucket and bucket[0] <= now - 60:
                bucket.popleft()
            if len(bucket) >= (20 if key[1] == "auth" else 120):
                return JSONResponse({"detail": "Request budget exceeded"}, status_code=429, headers={"Retry-After": "60"})
            bucket.append(now)
            buckets.move_to_end(key)
            while len(buckets) > 2048:
                buckets.popitem(last=False)
        request_id = secrets.token_hex(8)
        try:
            response = await call_next(request)
        except Exception:
            app.state.metrics["errors"] += 1
            # No exception or request payload: connection strings may contain secrets.
            logger.error(json.dumps({"event": "request_failed", "request_id": request_id}))
            response = JSONResponse({"detail": "Service unavailable", "request_id": request_id}, status_code=503)
        response.headers.update({"X-Request-ID": request_id, "X-Content-Type-Options": "nosniff",
                                 "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        logger.info(json.dumps({"event": "request", "request_id": request_id,
                                "method": request.method, "path": request.url.path,
                                "status": response.status_code, "duration_ms": round((time.monotonic() - started) * 1000)}))
        return response

    def db_session():
        with sessions() as db:
            yield db

    def audit(db, action, target, detail=None):
        db.add(AdminAudit(id=uuid4().hex, actor="owner-token", action=action, target=target,
                          detail=detail or {}, created_at=datetime.now(UTC).isoformat()))
        count = db.scalar(select(func.count(AdminAudit.id)))
        if count >= 10000:
            oldest = select(AdminAudit.id).order_by(AdminAudit.created_at, AdminAudit.id).limit(count - 9999)
            db.execute(delete(AdminAudit).where(AdminAudit.id.in_(oldest)))

    def save_setting(db, key, value):
        row = db.get(RuntimeSetting, key, with_for_update=True)
        if row is None:
            row = RuntimeSetting(key=key, value=value, updated_at=datetime.now(UTC).isoformat())
            db.add(row)
        else:
            row.value = value
            row.updated_at = datetime.now(UTC).isoformat()
        return row

    def current_user(request: Request, db=Depends(db_session)):
        session = db.get(Session, token_hash(request.cookies.get("fw_session", "")))
        if not session or session.expires <= int(time.time()):
            raise HTTPException(401, "Sign in required")
        user = db.get(User, session.user_id)
        if not user or not user.active:
            raise HTTPException(403, "Account is disabled")
        if request.method not in {"GET", "HEAD", "OPTIONS"} and not hmac.compare_digest(request.headers.get("x-csrf-token", ""), session.csrf):
            raise HTTPException(403, "Invalid CSRF token")
        return session

    def admin(request: Request):
        expected = os.getenv("ADMIN_TOKEN", "")
        supplied = request.headers.get("authorization", "")
        if len(expected) >= 32 and hmac.compare_digest(supplied, f"Bearer {expected}"):
            return
        session_token = token_hash(request.cookies.get("fw_session", ""))
        with sessions() as db:
            session = db.get(Session, session_token)
            user = db.get(User, session.user_id) if session and session.expires > int(time.time()) else None
            if not user or not user.active or user.role != "admin":
                raise HTTPException(401, "Administrator account required")
            if request.method not in {"GET", "HEAD", "OPTIONS"} and not hmac.compare_digest(
                    request.headers.get("x-csrf-token", ""), session.csrf):
                raise HTTPException(403, "Invalid CSRF token")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": "demo" if app.state.demo else "provider_observed",
                "automated_source_enabled": not app.state.demo,
                "live_enabled": False,
                "provider_verified": False, "bookable": False}

    @app.get("/api/ready")
    def ready(db=Depends(db_session)):
        db.execute(text("SELECT 1"))
        flag_row = db.get(RuntimeSetting, "flags")
        app.state.flags = flag_row.value if flag_row else {"maintenance": False, "calendar_enabled": True}
        app.state.maintenance = bool(app.state.flags.get("maintenance", False))
        # Check schema as well as connectivity.
        db.execute(select(User.id).limit(1))
        db.execute(select(FareObservation.id).limit(1))
        db.execute(select(DiscordChannel.user_id).limit(1))
        db.execute(select(DiscordWebhook.id).limit(1))
        db.execute(select(RuntimeSetting.key).limit(1))
        db.execute(select(ProviderConfig.id).limit(1))
        db.execute(select(AdminAudit.id).limit(1))
        db.execute(select(ScanRun.id).limit(1))
        db.execute(select(WorkerState.id).limit(1))
        db.execute(select(NotificationPreference.user_id).limit(1))
        db.execute(select(PushSubscription.id).limit(1))
        db.execute(select(DeliveryJob.id).limit(1))
        return {"status": "ready", "mode": "demo" if app.state.demo else "provider_observed"}

    @app.get("/api/airports")
    def airports(db=Depends(db_session)):
        routes = db.scalars(select(ObservedRoute).where(ObservedRoute.enabled.is_(True))).all()
        related_by_airport = {}
        for route in routes:
            related_by_airport.setdefault(route.origin, []).append(route)
            related_by_airport.setdefault(route.destination, []).append(route)
        entries = []
        for airport in AIRPORTS:
            related = related_by_airport.get(airport.code, [])
            observed = any(row.route_kind == "provider_observed" for row in related)
            candidate = any(row.route_kind == "candidate" for row in related)
            entries.append({"code": airport.code, "city": airport.city, "timezone": airport.timezone,
                            "service_status": "provider_observed" if observed else
                            "candidate_route" if candidate else "no_route_candidate"})
        return {"airports": entries,
                "note": "Route observations and historical candidates are not a current schedule or inventory guarantee."}

    @app.get("/api/routes")
    def route_catalog(origin: str | None = None, db=Depends(db_session)):
        origins = [origin.strip().upper()] if origin else None
        rows = routes_for_origins(db, origins) if origins else list(db.scalars(
            select(ObservedRoute).where(ObservedRoute.enabled.is_(True))
            .order_by(ObservedRoute.observations.desc(), ObservedRoute.last_seen.desc()).limit(200)))
        now = datetime.now(UTC)
        return {"complete": False,
                "source": "bts_historical_candidates_operator_candidates_and_provider_observations",
                "candidate_notice": "Historical route candidates are not current schedules or fare availability.",
                "routes": [{"id": row.id, "origin": row.origin, "destination": row.destination,
                            "source": row.source, "route_kind": row.route_kind,
                            "first_seen": row.first_seen, "last_seen": row.last_seen,
                            "observations": row.observations,
                            "fresh": row.route_kind == "provider_observed" and
                            now - datetime.fromisoformat(row.last_seen) <= timedelta(days=30)}
                           for row in rows]}

    @app.get("/api/account/preferences")
    def get_account_preferences(session=Depends(current_user), db=Depends(db_session)):
        row = db.get(AccountPreference, session.user_id)
        value = AccountPreferences.model_validate(row.value if row else {}).model_dump()
        return value

    @app.put("/api/account/preferences")
    def put_account_preferences(payload: AccountPreferences, session=Depends(current_user),
                                db=Depends(db_session)):
        row = db.get(AccountPreference, session.user_id, with_for_update=True)
        if row is None:
            row = AccountPreference(user_id=session.user_id, value=payload.model_dump())
            db.add(row)
        else:
            row.value = payload.model_dump()
        db.commit()
        return payload.model_dump()

    def search_results(query):
        if not query.destinations:
            with sessions() as db:
                observed = routes_for_origins(db, query.origins)
            destinations = list(dict.fromkeys(row.destination for row in observed))
            if not destinations:
                raise HTTPException(503, "No operator route candidates or recent provider-observed routes are cataloged for this origin yet. Route coverage is not exhaustive.")
            query = query.model_copy(update={"destinations": destinations})
        key = app.state.providers.key(query)
        cached = app.state.cache.get(key)
        if cached is not None:
            return {**cached, "calendar": cached.get("calendar", []) if app.state.flags.get("calendar_enabled", True) else [],
                    "cache": "hit", "cache_backend": app.state.cache.mode}
        with sessions() as db:
            runtime = db.get(RuntimeSetting, "application_settings")
            runtime = runtime.value if runtime else {}
        if not runtime.get("provider_enabled", True):
            raise HTTPException(503, "Live provider is disabled by the administrator; no cached result is available")
        for source in app.state.providers.sources:
            if not source.capabilities.demo:
                source.capabilities = replace(
                    source.capabilities,
                    requests_per_minute=int(runtime.get("provider_requests_per_minute", source.capabilities.requests_per_minute)),
                    ttl_seconds=int(runtime.get("provider_cache_ttl_seconds", source.capabilities.ttl_seconds)))
                source.cooldown_seconds = int(runtime.get("provider_failure_cooldown_seconds", 300))
        observations, unavailable = app.state.providers.observe(query, demo=app.state.demo)
        if observations and not app.state.demo:
            with sessions() as db:
                record_observations(db, observations)
        app.state.metrics["provider_calls"] += sum(not item.cached for item in observations) + len(unavailable)
        app.state.metrics["provider_failures"] += len(unavailable)
        if unavailable:
            failures = [{"source": source.adapter.name,
                         "failure_code": source.last_failure_code or "provider_unavailable",
                         "diagnostic": source.last_diagnostic}
                        for source in app.state.providers.sources
                        if source.adapter.name in unavailable]
            logger.warning(json.dumps({"event": "provider_unavailable", "failures": failures}))
        if not observations:
            if unavailable:
                raise HTTPException(503, "Configured provider unavailable or outside its request budget; retry later")
            raise HTTPException(503, "No provider is configured")
        days = {query.start_date + timedelta(days=i): {"matches": 0, "complete": 0,
                "pass_matches": 0, "prices": {}, "award_miles": {}}
                for i in range((query.end_date - query.start_date).days + 1)}
        trips, count = ranked_trips(query, [q for item in observations for q in item.quotes],
                                    limit=200, calendar=days)
        now = datetime.now(UTC).isoformat()
        source_names = sorted({item.source for item in observations})
        result = {"demo": app.state.demo, "bookable": False, "source": ", ".join(source_names), "retrieved_at": now,
                  "cache_ttl_seconds": app.state.cache.ttl, "total_matches": count,
                  "truncated": count > len(trips), "trips": [t.model_dump(mode="json") for t in trips],
                  "calendar": [{"date": day.isoformat(), **data} for day, data in days.items()],
                  "provider_status": [{"source": item.source, "fetched_at": item.fetched_at,
                                       "expires_at": item.expires_at, "complete": item.complete} for item in observations],
                  "unavailable_sources": unavailable,
                  "notice": ("DEMO — synthetic examples, not live or bookable fares. Unknown fees are not zero."
                             if app.state.demo else
                             "Unofficial Frontier website observations; not endorsed by Frontier. Search coverage may be partial, and prices or GoWild eligibility can change. Recheck directly with Frontier. Not a booking.")}
        if not unavailable:
            app.state.cache.put(key, result)
        app.state.metrics["last_success"] = now
        return {**result,
                "calendar": result["calendar"] if app.state.flags.get("calendar_enabled", True) else [],
                "cache": "miss", "cache_backend": app.state.cache.mode}

    @app.post("/api/search", response_model=SearchResponse)
    def search(query: Search):
        with sessions() as db:
            settings = db.get(RuntimeSetting, "application_settings")
            limits = settings.value if settings else {}
        max_party = int(limits.get("max_party_size", 9))
        max_origins = int(limits.get("max_origins", 8))
        max_destinations = int(limits.get("max_destinations", 12))
        max_days = int(limits.get("max_search_days", 180))
        if query.party > max_party or len(query.origins) > max_origins or len(query.destinations) > max_destinations:
            raise HTTPException(422, "Search exceeds the current party or airport limit")
        if (query.end_date - query.start_date).days > max_days or (
                query.return_end_date and (query.return_end_date - query.start_date).days > max_days):
            raise HTTPException(422, "Search exceeds the configured travel horizon")
        app.state.metrics["searches"] += 1
        return search_results(query)

    def issue_session(user, db, response):
        raw, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        db.execute(delete(Session).where(Session.expires < int(time.time())))
        db.add(Session(id=token_hash(raw), user_id=user.id, csrf=csrf, expires=int(time.time()) + 86400 * 7))
        db.commit()
        response.set_cookie("fw_session", raw, max_age=86400 * 7, httponly=True, samesite="strict",
                            secure=os.getenv("COOKIE_SECURE", "false").lower() == "true", path="/api")
        return {"username": user.username, "csrf_token": csrf}

    @app.post("/api/auth/register", status_code=201)
    def register(credentials: Credentials, response: Response, db=Depends(db_session)):
        settings = db.get(RuntimeSetting, "application_settings")
        if settings and not settings.value.get("registration_enabled", True):
            raise HTTPException(403, "New account registration is currently disabled")
        user = User(id=uuid4().hex, username=credentials.username.lower(), password=password_hash(credentials.password))
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "Username unavailable") from None
        return issue_session(user, db, response)

    @app.post("/api/auth/login")
    def login(credentials: LoginCredentials, response: Response, db=Depends(db_session)):
        user = db.scalar(select(User).where(User.username == credentials.username.lower()))
        # Run scrypt for unknown users too, reducing username timing differences.
        valid = password_valid(credentials.password, user.password if user else password_hash("dummy-password"))
        if not user or not valid:
            raise HTTPException(401, "Invalid username or password")
        if not user.active:
            raise HTTPException(403, "Account is disabled")
        if user.must_change_password:
            raise HTTPException(403, "Use the protected administrator setup page to change the initial password")
        return issue_session(user, db, response)

    @app.post("/api/admin/bootstrap", dependencies=[Depends(admin)], status_code=201)
    def bootstrap_admin(db=Depends(db_session)):
        if (db.scalar(select(func.count(User.id)).where(User.role == "admin"))
                or db.scalar(select(User.id).where(User.username == "admin"))):
            raise HTTPException(409, "Administrator bootstrap is disabled because an administrator already exists")
        user = User(id=uuid4().hex, username="admin", password=password_hash("admin"),
                    role="admin", active=True, must_change_password=True)
        db.add(user)
        audit(db, "user.bootstrap_created", user.id, {"username": "admin", "password_change_required": True})
        db.commit()
        return {"username": user.username, "must_change_password": True,
                "note": "Initial password cannot be used for public login; change it at /admin/setup."}

    @app.post("/api/admin/bootstrap/password", dependencies=[Depends(admin)])
    def change_bootstrap_password(payload: InitialPassword, db=Depends(db_session)):
        user = db.scalar(select(User).where(User.username == "admin"))
        if not user or user.role != "admin" or not user.must_change_password:
            raise HTTPException(409, "No initial administrator password change is pending")
        user.password = password_hash(payload.new_password)
        user.must_change_password = False
        audit(db, "user.bootstrap_password_changed", user.id, {"username": "admin"})
        db.commit()
        return {"username": user.username, "must_change_password": False}

    @app.get("/api/auth/me")
    def me(session=Depends(current_user), db=Depends(db_session)):
        user = db.get(User, session.user_id)
        return {"username": user.username, "csrf_token": session.csrf}

    @app.post("/api/auth/logout", status_code=204)
    def logout(response: Response, session=Depends(current_user), db=Depends(db_session)):
        db.delete(db.get(Session, session.id))
        db.commit()
        response.delete_cookie("fw_session", path="/api")

    @app.get("/api/wishes")
    def list_wishes(session=Depends(current_user), db=Depends(db_session)):
        wishes = db.scalars(select(Wish).where(Wish.user_id == session.user_id).order_by(Wish.created_at)).all()
        mode = "demo" if app.state.demo else "provider_observed"
        worker = db.get(WorkerState, "main")
        result = []
        for wish in wishes:
            snapshot = history_for(db, WishInput.model_validate(wish.payload).search)
            observed = snapshot["observations"]
            result.append({"id": wish.id, **wish.payload, "created_at": wish.created_at,
                           "last_scan_at": max((row["checked_at"] for row in observed), default=None),
                           "matching_observations": sum(row["available"] for row in observed),
                           "next_scan_at": worker.next_scan_at if worker else None})
        return {"wishes": result, "mode": mode}

    @app.post("/api/account/fare-observations/preview")
    def preview_fare_observation(payload: FareModelInput, session=Depends(current_user)):
        normalized = normalize_fare_model(payload)
        return {**normalized, "provider_verified": False,
                "provenance": "user_submitted_preview", "stored": False}

    @app.post("/api/account/fare-observations", status_code=201)
    def import_fare_observation(payload: FareModelInput, session=Depends(current_user), db=Depends(db_session)):
        normalized = normalize_fare_model(payload)
        digest = import_hash(normalized)
        existing = db.scalar(select(UserFareImport).where(
            UserFareImport.user_id == session.user_id, UserFareImport.payload_hash == digest))
        if existing:
            return {"id": existing.id, **existing.payload, "duplicate": True}
        if db.scalar(select(func.count(UserFareImport.id)).where(
                UserFareImport.user_id == session.user_id)) >= 500:
            raise HTTPException(409, "Maximum 500 imported fare observations per account")
        row = UserFareImport(id=uuid4().hex, user_id=session.user_id,
                             trip_identity=normalized["trip_identity"], payload_hash=digest,
                             payload=normalized, imported_at=datetime.now(UTC).isoformat())
        db.add(row)
        db.commit()
        return {"id": row.id, **row.payload, "duplicate": False}

    @app.get("/api/account/fare-observations")
    def list_fare_observations(session=Depends(current_user), db=Depends(db_session)):
        rows = db.scalars(select(UserFareImport).where(UserFareImport.user_id == session.user_id)
                          .order_by(UserFareImport.imported_at.desc()).limit(100)).all()
        return {"source": "user_submitted", "provider_verified": False,
                "observations": [{"id": row.id, **row.payload, "imported_at": row.imported_at}
                                 for row in rows]}

    @app.delete("/api/account/fare-observations/{observation_id}", status_code=204)
    def delete_fare_observation(observation_id: str, session=Depends(current_user), db=Depends(db_session)):
        row = db.get(UserFareImport, observation_id)
        if not row or row.user_id != session.user_id:
            raise HTTPException(404, "Fare observation not found")
        db.delete(row)
        db.commit()

    def validate_discord_targets(payload, user_id, db):
        selected = payload.alerts.discord_webhook_ids
        if selected:
            owned_ids = set(db.scalars(select(DiscordWebhook.id).where(
                DiscordWebhook.user_id == user_id, DiscordWebhook.id.in_(selected))))
            if owned_ids != set(selected):
                raise HTTPException(422, "A selected Discord webhook is unavailable for this account")

    @app.post("/api/wishes", status_code=201)
    def save_wish(payload: WishInput, session=Depends(current_user), db=Depends(db_session)):
        validate_discord_targets(payload, session.user_id, db)
        normalized = payload.model_dump(mode="json")
        existing = db.scalars(select(Wish).where(Wish.user_id == session.user_id)).all()
        for wish in existing:
            if (wish.payload.get("search") == normalized["search"]
                    and wish.payload.get("watch_mode", "fixed") == normalized["watch_mode"]
                    and wish.payload.get("rolling_days", 14) == normalized["rolling_days"]):
                return {"id": wish.id, **wish.payload, "duplicate": True,
                        "mode": "demo" if app.state.demo else "provider_observed"}
        if db.scalar(select(func.count(Wish.id)).where(Wish.user_id == session.user_id)) >= 30:
            raise HTTPException(409, "Maximum 30 wishes per account")
        wish = Wish(id=uuid4().hex, user_id=session.user_id, payload=normalized)
        db.add(wish)
        db.commit()
        return {"id": wish.id, **wish.payload, "duplicate": False,
                "mode": "demo" if app.state.demo else "provider_observed"}

    def owned(wish_id, session, db):
        wish = db.get(Wish, wish_id)
        if not wish or wish.user_id != session.user_id:
            raise HTTPException(404, "Wish not found")
        return wish

    @app.get("/api/wishes/{wish_id}")
    def get_wish(wish_id: str, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        return {"id": wish.id, **wish.payload, "mode": "demo" if app.state.demo else "provider_observed"}

    @app.put("/api/wishes/{wish_id}")
    def update_wish(wish_id: str, payload: WishInput, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        validate_discord_targets(payload, session.user_id, db)
        wish.payload = payload.model_dump(mode="json")
        db.commit()
        return {"id": wish.id, **wish.payload, "mode": "demo" if app.state.demo else "provider_observed"}

    @app.delete("/api/wishes/{wish_id}", status_code=204)
    def remove_wish(wish_id: str, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        db.execute(delete(AlertEvent).where(AlertEvent.wish_id == wish_id))
        db.execute(delete(DeliveryJob).where(DeliveryJob.wish_id == wish_id))
        db.delete(wish)
        db.commit()

    @app.get("/api/wishes/{wish_id}/preview")
    def alert_preview(wish_id: str, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        query = WishInput.model_validate(wish.payload).search
        observations, unavailable = app.state.providers.observe(query, demo=app.state.demo)
        trips, _ = ranked_trips(query, [q for item in observations for q in item.quotes], limit=3)
        return {"demo": app.state.demo, "delivery": "disabled", "unavailable_sources": unavailable,
                "alerts": [preview(t) for t in trips[:3]]}

    @app.get("/api/wishes/{wish_id}/history")
    def fare_history(wish_id: str, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        return history_for(db, WishInput.model_validate(wish.payload).search)

    @app.get("/api/discord")
    def discord_status(session=Depends(current_user), db=Depends(db_session)):
        channel = db.get(DiscordChannel, session.user_id)
        endpoints = db.scalars(select(DiscordWebhook).where(DiscordWebhook.user_id == session.user_id)
                               .order_by(DiscordWebhook.name).limit(10)).all()
        global_row = db.get(RuntimeSetting, "notification_channels")
        return {"enabled": cipher() is not None, "configured": channel is not None,
                "status": channel.status if channel else None,
                "cooldown_minutes": channel.cooldown_minutes if channel else 30,
                "webhooks": [{"id": endpoint.id, "name": endpoint.name, "enabled": endpoint.enabled,
                              "status": endpoint.status, "cooldown_minutes": endpoint.cooldown_minutes,
                              "last_success_at": db.scalar(select(DiscordJob.completed_at).where(
                                  DiscordJob.webhook_id == endpoint.id, DiscordJob.state == "delivered")
                                  .order_by(DiscordJob.completed_at.desc()).limit(1)),
                              "next_test_at": endpoint.last_test + 60 if endpoint.last_test else 0,
                              "last_validation_at": endpoint.last_validation or 0}
                             for endpoint in endpoints],
                "delivery_available": bool(global_row and global_row.value.get("discord"))
                                      and runtime_channel_ready("discord")}

    @app.post("/api/discord/webhooks", status_code=201)
    def add_discord_webhook(payload: DiscordWebhookInput, session=Depends(current_user), db=Depends(db_session)):
        if cipher() is None:
            raise HTTPException(503, "Discord webhook encryption is not configured")
        if db.scalar(select(func.count(DiscordWebhook.id)).where(
                DiscordWebhook.user_id == session.user_id)) >= 10:
            raise HTTPException(409, "Maximum 10 Discord webhooks per account")
        try:
            encrypted = protect(payload.webhook.get_secret_value())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        endpoint = DiscordWebhook(id=uuid4().hex, user_id=session.user_id, name=payload.name,
                                  encrypted_url=encrypted, cooldown_minutes=payload.cooldown_minutes)
        db.add(endpoint)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "A webhook with that name already exists") from None
        return {"id": endpoint.id, "name": endpoint.name, "enabled": endpoint.enabled,
                "cooldown_minutes": endpoint.cooldown_minutes, "status": endpoint.status}

    @app.post("/api/discord/webhooks/{webhook_id}/validate")
    def validate_discord_webhook(webhook_id: str, session=Depends(current_user), db=Depends(db_session)):
        endpoint = db.get(DiscordWebhook, webhook_id, with_for_update=True)
        if not endpoint or endpoint.user_id != session.user_id:
            raise HTTPException(404, "Discord webhook not found")
        now = datetime.now(UTC)
        remaining = (endpoint.last_validation or 0) + 15 - int(now.timestamp())
        if remaining > 0:
            raise HTTPException(429, "Please wait before validating this webhook again",
                                headers={"Retry-After": str(remaining)})
        if not endpoint.enabled:
            raise HTTPException(409, "Enable this webhook before validation")
        encryptor = cipher()
        if encryptor is None:
            raise HTTPException(503, "Discord webhook encryption is unavailable")
        try:
            url = encryptor.decrypt(endpoint.encrypted_url.encode()).decode()
        except Exception:
            raise HTTPException(503, "Saved webhook could not be decrypted") from None
        valid, diagnostic = validate_webhook(url)
        endpoint.last_validation = int(now.timestamp())
        endpoint.status = "ready" if valid else "failed"
        db.commit()
        return {"valid": valid, "checked_at": now.isoformat(), "diagnostic": diagnostic,
                "message": "Discord confirmed this webhook." if valid else
                discord_error_description(diagnostic)}

    @app.patch("/api/discord/webhooks/{webhook_id}")
    def update_discord_webhook(webhook_id: str, payload: DiscordWebhookUpdate,
                               session=Depends(current_user), db=Depends(db_session)):
        endpoint = db.get(DiscordWebhook, webhook_id, with_for_update=True)
        if not endpoint or endpoint.user_id != session.user_id:
            raise HTTPException(404, "Discord webhook not found")
        if payload.name is not None:
            endpoint.name = payload.name
        if payload.enabled is not None:
            endpoint.enabled = payload.enabled
            if not endpoint.enabled:
                now = datetime.now(UTC).isoformat()
                for job in db.scalars(select(DiscordJob).where(
                        DiscordJob.webhook_id == endpoint.id, DiscordJob.state == "pending")):
                    job.state, job.failure_code = "cancelled", "webhook_disabled"
                    job.updated_at = job.completed_at = now
        if payload.cooldown_minutes is not None:
            endpoint.cooldown_minutes = payload.cooldown_minutes
        if payload.webhook is not None:
            try:
                endpoint.encrypted_url = protect(payload.webhook.get_secret_value())
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            endpoint.status = "ready"
        db.commit()
        return {"id": endpoint.id, "name": endpoint.name, "enabled": endpoint.enabled,
                "cooldown_minutes": endpoint.cooldown_minutes, "status": endpoint.status}

    @app.delete("/api/discord/webhooks/{webhook_id}", status_code=204)
    def delete_discord_webhook(webhook_id: str, session=Depends(current_user), db=Depends(db_session)):
        endpoint = db.get(DiscordWebhook, webhook_id, with_for_update=True)
        if not endpoint or endpoint.user_id != session.user_id:
            raise HTTPException(404, "Discord webhook not found")
        now = datetime.now(UTC).isoformat()
        for job in db.scalars(select(DiscordJob).where(DiscordJob.webhook_id == endpoint.id)):
            if job.state in ("pending", "sending", "claimed"):
                job.state, job.failure_code = "cancelled", "webhook_deleted"
                job.updated_at = job.completed_at = now
            job.webhook_id = None
        for wish in db.scalars(select(Wish).where(Wish.user_id == session.user_id)):
            payload = WishInput.model_validate(wish.payload)
            selected = [item for item in payload.alerts.discord_webhook_ids if item != endpoint.id]
            if selected != payload.alerts.discord_webhook_ids:
                wish.payload = payload.model_copy(update={"alerts": payload.alerts.model_copy(
                    update={"discord_webhook_ids": selected})}).model_dump(mode="json")
        db.delete(endpoint)
        db.commit()

    @app.post("/api/discord/webhooks/{webhook_id}/test", status_code=202)
    def test_discord_webhook(webhook_id: str, session=Depends(current_user), db=Depends(db_session)):
        endpoint = db.get(DiscordWebhook, webhook_id, with_for_update=True)
        if not endpoint or endpoint.user_id != session.user_id:
            raise HTTPException(404, "Discord webhook not found")
        global_row = db.get(RuntimeSetting, "notification_channels")
        if not endpoint.enabled or not (global_row and global_row.value.get("discord")) \
                or not runtime_channel_ready("discord"):
            raise HTTPException(409, "Discord delivery is not enabled by the operator")
        job_id = schedule_webhook(db, endpoint, datetime.now(UTC),
                                  trip_message({}, test=True))
        if not job_id:
            raise HTTPException(429, "Wait at least one minute between test notifications")
        wake_delivery_worker()
        return {"status": "queued", "job_id": job_id, "next_test_at": endpoint.last_test + 60}

    @app.get("/api/notification-preferences")
    def notification_preferences(session=Depends(current_user), db=Depends(db_session)):
        pref = db.get(NotificationPreference, session.user_id)
        channels_row = db.get(RuntimeSetting, "notification_channels")
        channels = channels_row.value if channels_row else {}
        subs = db.scalar(select(func.count(PushSubscription.id)).where(
            PushSubscription.user_id == session.user_id))
        return {"email_address": pref.email_address if pref else None,
                "email_enabled": pref.email_enabled if pref else False,
                "push_enabled": pref.push_enabled if pref else False,
                "timezone": pref.timezone if pref else "America/Chicago",
                "quiet_start": pref.quiet_start if pref else 22,
                "quiet_end": pref.quiet_end if pref else 8,
                "cooldown_minutes": pref.cooldown_minutes if pref else 30,
                "push_subscribed": bool(subs), "push_count": subs or 0,
                "email_ready": bool(channels.get("email") and email_ready()),
                "push_ready": bool(channels.get("browser_push") and push_ready()),
                "push_public_key": os.getenv("WEBPUSH_PUBLIC_KEY")
                if channels.get("browser_push") and push_ready() else None}

    @app.put("/api/notification-preferences")
    def save_notification_preferences(settings: NotificationPreferencesInput,
                                      session=Depends(current_user), db=Depends(db_session)):
        channels_row = db.get(RuntimeSetting, "notification_channels")
        channels = channels_row.value if channels_row else {}
        if settings.email_enabled and not (channels.get("email") and email_ready()):
            raise HTTPException(409, "Email delivery is not configured by the operator")
        if settings.push_enabled and not (channels.get("browser_push") and push_ready()):
            raise HTTPException(409, "Browser push is not configured by the operator")
        if settings.push_enabled and not db.scalar(select(PushSubscription.id).where(
                PushSubscription.user_id == session.user_id).limit(1)):
            raise HTTPException(409, "Enable a browser subscription before opting in")
        pref = db.get(NotificationPreference, session.user_id, with_for_update=True)
        if pref is None:
            pref = NotificationPreference(user_id=session.user_id)
            db.add(pref)
        for name, value in settings.model_dump().items():
            setattr(pref, name, value)
        db.commit()
        return {"email_enabled": pref.email_enabled, "push_enabled": pref.push_enabled,
                "quiet_start": pref.quiet_start, "quiet_end": pref.quiet_end,
                "cooldown_minutes": pref.cooldown_minutes}

    @app.post("/api/notifications/push-subscription", status_code=201)
    def save_push_subscription(subscription: PushSubscriptionInput,
                               session=Depends(current_user), db=Depends(db_session)):
        if not push_ready():
            raise HTTPException(503, "Browser push is not configured by the operator")
        try:
            encrypted = secret_cipher("NOTIFICATION_ENCRYPTION_KEY_FILE").encrypt(
                json.dumps(subscription.model_dump(), separators=(",", ":")).encode()).decode()
        except Exception:
            raise HTTPException(503, "Subscription encryption is unavailable") from None
        ident = hashlib.sha256(subscription.endpoint.encode()).hexdigest()
        existing = db.get(PushSubscription, ident, with_for_update=True)
        if existing and existing.user_id != session.user_id:
            raise HTTPException(409, "Subscription already belongs to another account")
        if existing is None:
            existing = PushSubscription(id=ident, user_id=session.user_id, ciphertext=encrypted,
                                        created_at=datetime.now(UTC).isoformat())
            db.add(existing)
        else:
            existing.ciphertext = encrypted
            existing.created_at = datetime.now(UTC).isoformat()
        db.commit()
        return {"configured": True}

    @app.delete("/api/notifications/push-subscription", status_code=204)
    def remove_push_subscriptions(session=Depends(current_user), db=Depends(db_session)):
        db.execute(delete(PushSubscription).where(PushSubscription.user_id == session.user_id))
        pref = db.get(NotificationPreference, session.user_id, with_for_update=True)
        if pref:
            pref.push_enabled = False
        db.commit()

    @app.get("/api/notifications/history")
    def notification_history(session=Depends(current_user), db=Depends(db_session)):
        rows = db.scalars(select(DeliveryJob).where(DeliveryJob.user_id == session.user_id)
                          .order_by(DeliveryJob.created_at.desc()).limit(30)).all()
        discord_rows = db.scalars(select(DiscordJob).where(DiscordJob.user_id == session.user_id)
                                  .order_by(DiscordJob.created.desc()).limit(30)).all()
        return {"items": [{"id": row.id, "channel": row.channel, "status": row.status,
                           "created_at": row.created_at, "updated_at": row.created_at,
                           "completed_at": None, "failure_code": row.failure_code}
                          for row in rows] +
                         [{"id": row.id, "channel": "discord",
                           "status": "queued" if row.state == "pending" else row.state,
                           "created_at": datetime.fromtimestamp(row.created, UTC).isoformat(),
                           "updated_at": row.updated_at, "completed_at": row.completed_at,
                           "failure_code": row.failure_code, "failure_diagnostic": row.failure_diagnostic,
                           "webhook_id": row.webhook_id, "is_test": row.wish_id is None} for row in discord_rows]}

    @app.post("/api/notifications/{channel}/test", status_code=202)
    def test_notification(channel: str, session=Depends(current_user), db=Depends(db_session)):
        if channel not in {"email", "browser_push"}:
            raise HTTPException(404, "Notification channel not found")
        pref = db.get(NotificationPreference, session.user_id)
        global_row = db.get(RuntimeSetting, "notification_channels")
        globally_enabled = bool(global_row and global_row.value.get(channel))
        opted = bool(pref and (pref.email_enabled if channel == "email" else pref.push_enabled))
        if not globally_enabled or not opted or not runtime_channel_ready(channel):
            raise HTTPException(409, "Operator configuration and personal opt-in are both required")
        now = datetime.now(UTC)
        if pref and now.timestamp() - (pref.last_email_delivery if channel == "email"
                                      else pref.last_push_delivery) < 60:
            raise HTTPException(429, "Wait one minute between test notifications")
        ident = uuid4().hex
        db.add(DeliveryJob(id=ident, user_id=session.user_id, wish_id=None, channel=channel,
                           event_key=ident, subject="FareWander demo notification test",
                           content="FareWander DEMO notification test. This is synthetic and not a fare.",
                           created_at=now.isoformat(), status="pending"))
        db.commit()
        wake_delivery_worker()
        return {"status": "queued"}

    @app.put("/api/discord", status_code=204)
    def save_discord(settings: DiscordSettings, session=Depends(current_user), db=Depends(db_session)):
        if cipher() is None:
            raise HTTPException(503, "Discord delivery is disabled")
        channel = db.get(DiscordChannel, session.user_id, with_for_update=True)
        if settings.webhook is not None:
            try:
                encrypted = protect(settings.webhook.get_secret_value())
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            if channel is None:
                channel = DiscordChannel(user_id=session.user_id, encrypted_url=encrypted,
                                         cooldown_minutes=settings.cooldown_minutes)
                db.add(channel)
            else:
                channel.encrypted_url = encrypted
                channel.status = "ready"
                db.execute(delete(DiscordJob).where(DiscordJob.user_id == session.user_id,
                                                     DiscordJob.state == "pending"))
        if channel is None:
            raise HTTPException(422, "Enter a Discord webhook URL")
        channel.cooldown_minutes = settings.cooldown_minutes
        db.commit()

    @app.delete("/api/discord", status_code=204)
    def remove_discord(session=Depends(current_user), db=Depends(db_session)):
        db.execute(delete(DiscordJob).where(DiscordJob.user_id == session.user_id))
        db.execute(delete(DiscordWebhook).where(DiscordWebhook.user_id == session.user_id))
        db.execute(delete(DiscordChannel).where(DiscordChannel.user_id == session.user_id))
        db.commit()

    @app.post("/api/discord/test", status_code=202)
    def test_discord(session=Depends(current_user), db=Depends(db_session)):
        if cipher() is None:
            raise HTTPException(503, "Discord delivery is disabled")
        channel = db.get(DiscordChannel, session.user_id, with_for_update=True)
        if not channel:
            raise HTTPException(404, "Configure a Discord webhook first")
        job_id = schedule(db, channel, datetime.now(UTC), "FareWander TEST · Discord notification test.")
        if not job_id:
            raise HTTPException(429, "Wait at least one minute between test notifications")
        wake_delivery_worker()
        return {"status": "queued", "job_id": job_id}

    @app.delete("/api/account", status_code=204)
    def delete_account(response: Response, session=Depends(current_user), db=Depends(db_session)):
        wish_ids = select(Wish.id).where(Wish.user_id == session.user_id)
        db.execute(delete(AlertEvent).where(AlertEvent.wish_id.in_(wish_ids)))
        db.execute(delete(Wish).where(Wish.user_id == session.user_id))
        db.execute(delete(Session).where(Session.user_id == session.user_id))
        db.execute(delete(DiscordJob).where(DiscordJob.user_id == session.user_id))
        db.execute(delete(DiscordWebhook).where(DiscordWebhook.user_id == session.user_id))
        db.execute(delete(DiscordChannel).where(DiscordChannel.user_id == session.user_id))
        db.execute(delete(DeliveryJob).where(DeliveryJob.user_id == session.user_id))
        db.execute(delete(PushSubscription).where(PushSubscription.user_id == session.user_id))
        db.execute(delete(NotificationPreference).where(NotificationPreference.user_id == session.user_id))
        db.execute(delete(UserFareImport).where(UserFareImport.user_id == session.user_id))
        db.execute(delete(User).where(User.id == session.user_id))
        db.commit()
        response.delete_cookie("fw_session", path="/api")

    @app.get("/api/admin/diagnostics", dependencies=[Depends(admin)])
    def diagnostics(db=Depends(db_session)):
        return {"provider": app.state.provider.health(), "providers": app.state.providers.health(), "metrics": app.state.metrics,
                "cache": {"backend": app.state.cache.mode, "hits": app.state.cache.hits, "ttl_seconds": app.state.cache.ttl},
                "database": "connected" if db.scalar(text("SELECT 1")) else "unavailable",
                "scanning": {"automated_source_enabled": not app.state.demo, "interval_seconds": 43200, "max_wishes_per_run": 30,
                             "delivery": "discord_opt_in" if cipher() else "demo_outbox_only", "outbox_events": db.scalar(select(func.count(AlertEvent.id)))},
                "retention": {"sessions_days": 7, "outbox_days": 30},
                "limitations": ([] if not app.state.demo else ["No live provider"]) + ["Searches are never reservations"]}

    @app.get("/api/admin/dashboard", dependencies=[Depends(admin)])
    def admin_dashboard(q: str = "", db=Depends(db_session)):
        schedule_row = db.get(RuntimeSetting, "schedule")
        schedule_data = {"interval_seconds": 43200, "max_wishes_per_run": 30,
                         "history_days": 30, "audit_days": 90, "discovery_enabled": False,
                         "discovery_catalog_auto_update": False,
                         "discovery_budget_per_run": 0, "discovery_daily_budget": 12,
                         "discovery_request_units_per_run": 12,
                         "discovery_requests_per_minute": 2,
                         "discovery_interactive_reserve_per_minute": 6,
                         "discovery_early_booking_days": 30,
                         "discovery_early_every_runs": 4,
                         "discovery_max_stops": 1,
                         "discovery_return_nights": [1, 2], "discovery_origins": [],
                         "discovery_catalog_refresh_days": 30,
                         "discovery_party": 2,
                         **(schedule_row.value if schedule_row else {})}
        flag_row = db.get(RuntimeSetting, "flags")
        flags = flag_row.value if flag_row else {"maintenance": False, "calendar_enabled": True}
        channels_row = db.get(RuntimeSetting, "notification_channels")
        channels = channels_row.value if channels_row else {"discord": False, "email": False, "browser_push": False}
        app_settings_row = db.get(RuntimeSetting, "application_settings")
        app_settings = {"registration_enabled": True, "max_party_size": 9, "max_origins": 8,
                        "max_destinations": 12, "max_search_days": 180,
                        "notification_limit_per_hour": 20, "provider_enabled": True,
                        "provider_requests_per_minute": 12, "provider_max_concurrency": 1,
                        "provider_cache_ttl_seconds": 1800, "provider_failure_cooldown_seconds": 300,
                        "observation_retention_days": 30,
                        **(app_settings_row.value if app_settings_row else {})}
        user_query = select(User).order_by(User.username)
        search_text = q.strip()[:64]
        if search_text:
            user_query = user_query.where(User.username.ilike(f"%{search_text}%"))
        users = db.scalars(user_query.limit(100)).all()
        runs = db.scalars(select(ScanRun).order_by(ScanRun.requested_at.desc()).limit(20)).all()
        worker = db.get(WorkerState, "main")
        providers = db.scalars(select(ProviderConfig).order_by(ProviderConfig.name).limit(50)).all()
        counts = {"users": db.scalar(select(func.count(User.id))),
                  "active_users": db.scalar(select(func.count(User.id)).where(User.active.is_(True))),
                  "wishes": db.scalar(select(func.count(Wish.id))),
                  "scan_queued": db.scalar(select(func.count(ScanRun.id)).where(ScanRun.status == "queued")),
                  "scan_running": db.scalar(select(func.count(ScanRun.id)).where(ScanRun.status == "running")),
                  "observations": db.scalar(select(func.count(FareObservation.id))),
                  "changes": db.scalar(select(func.count(FareChange.id))),
                  "discord_pending": db.scalar(select(func.count(DiscordJob.id)).where(DiscordJob.state == "pending")),
                  "discord_webhooks": db.scalar(select(func.count(DiscordWebhook.id))),
                  "delivery_pending": db.scalar(select(func.count(DeliveryJob.id)).where(DeliveryJob.status == "pending")),
                  "delivery_failed": db.scalar(select(func.count(DeliveryJob.id)).where(DeliveryJob.status == "failed")),
                  "observed_routes": db.scalar(select(func.count(ObservedRoute.id)).where(ObservedRoute.enabled.is_(True)))}
        counts["candidate_routes"] = db.scalar(select(func.count(ObservedRoute.id)).where(
            ObservedRoute.enabled.is_(True), ObservedRoute.route_kind == "candidate"))
        counts["provider_observed_routes"] = db.scalar(select(func.count(ObservedRoute.id)).where(
            ObservedRoute.enabled.is_(True), ObservedRoute.route_kind == "provider_observed"))
        route_refresh_row = db.get(RuntimeSetting, "route_catalog_refresh")
        candidate_budget = int(schedule_data.get("discovery_budget_per_run", 0))
        priority_origins = schedule_data.get("discovery_origins", [])
        priority_routes = (db.scalar(select(func.count(ObservedRoute.id)).where(
            ObservedRoute.enabled.is_(True),
            ObservedRoute.route_kind.in_(("candidate", "provider_observed")),
            (ObservedRoute.origin.in_(priority_origins) | ObservedRoute.destination.in_(priority_origins)))) or 0) if priority_origins else 0
        scannable_routes = (db.scalar(select(func.count(ObservedRoute.id)).where(
            ObservedRoute.enabled.is_(True),
            ObservedRoute.route_kind.in_(("candidate", "provider_observed")))) or 0)
        interval_hours = int(schedule_data.get("interval_seconds", 43200)) / 3600
        unit_limit = min(int(schedule_data.get("discovery_daily_budget", 12)),
                         int(schedule_data.get("discovery_request_units_per_run", 12)))
        daily_checks = min(unit_limit // 2, int(candidate_budget * 24 / max(1, interval_hours)))
        cycle_hours = (int((scannable_routes + daily_checks - 1) / daily_checks) * 24
                       if daily_checks else None)
        priority_cycle_hours = (int((priority_routes + daily_checks - 1) / daily_checks) * 24
                                if daily_checks and priority_routes else None)
        today = datetime.now(UTC).date().isoformat()
        checked_today = db.scalar(select(func.count(ScanTask.id)).where(
            ScanTask.last_checked_at >= today)) or 0
        successful_today = db.scalar(select(func.count(ScanTask.id)).where(
            ScanTask.last_checked_at >= today,
            ScanTask.state.in_(("observed", "cached", "empty")))) or 0
        partial_failed_today = db.scalar(select(func.count(ScanTask.id)).where(
            ScanTask.last_checked_at >= today,
            ScanTask.state.in_(("checked_partial", "provider_unavailable")))) or 0
        gowild_today = db.scalar(select(func.count(FareObservation.id)).where(
            FareObservation.demo.is_(False), FareObservation.available.is_(True),
            FareObservation.fare_mode == "pass", FareObservation.checked_at >= today)) or 0
        cache_hits_today = db.scalar(select(func.count(ScanTask.id)).where(
            ScanTask.last_checked_at >= today, ScanTask.state == "cached")) or 0
        known_route_keys = set(db.execute(select(ObservedRoute.origin, ObservedRoute.destination).where(
            ObservedRoute.enabled.is_(True),
            ObservedRoute.route_kind.in_(("candidate", "provider_observed")))).all())
        checked_route_keys = set(db.execute(select(ScanTask.origin, ScanTask.destination).where(
            ScanTask.last_checked_at >= (datetime.now(UTC) - timedelta(days=30)).isoformat())).all())
        coverage_pct = (round(100 * len(checked_route_keys & known_route_keys) / scannable_routes, 1)
                        if scannable_routes else 0.0)
        priority_freshness = (db.scalar(select(func.max(ScanTask.last_checked_at)).where(
            ScanTask.origin.in_(priority_origins) | ScanTask.destination.in_(priority_origins)))
                              if priority_origins else None)
        usage_row = db.get(RuntimeSetting, "discovery_usage")
        usage_data = usage_row.value if usage_row and usage_row.value.get("date") == today else {}
        scanner_metrics = {
            "checks_today": checked_today, "successful_observations_today": successful_today,
            "gowild_opportunities_today": gowild_today,
            "active_route_coverage_30d_percent": coverage_pct,
            "cache_efficiency_today_percent": round(100 * cache_hits_today / max(1, checked_today), 1),
            "priority_route_last_checked_at": priority_freshness,
            "failed_or_partial_today": partial_failed_today,
            "request_units_today": int(usage_data.get("request_units", 0)),
            "daily_request_unit_budget": int(schedule_data.get("discovery_daily_budget", 12)),
        }
        try:
            if engine.dialect.name == "postgresql":
                counts["database_bytes"] = db.scalar(select(func.pg_database_size(func.current_database())))
        except Exception:
            counts["database_bytes"] = None
        rss = None
        try:
            rss_line = next(line for line in open("/proc/self/status") if line.startswith("VmRSS:"))
            rss = int(rss_line.split()[1]) * 1024
        except (OSError, StopIteration, ValueError):
            pass
        cgroup_memory = None
        try:
            cgroup_memory = int(open("/sys/fs/cgroup/memory.current").read())
        except (OSError, ValueError):
            pass
        cpu_limit = None
        try:
            quota, period = open("/sys/fs/cgroup/cpu.max").read().split()
            cpu_limit = os.cpu_count() if quota == "max" else round(int(quota) / int(period), 2)
        except (OSError, ValueError, ZeroDivisionError):
            pass
        audit_rows = db.scalars(select(AdminAudit).order_by(AdminAudit.created_at.desc()).limit(30)).all()
        deliveries = db.scalars(select(DeliveryJob).order_by(DeliveryJob.created_at.desc()).limit(30)).all()
        discord_deliveries = db.scalars(select(DiscordJob).order_by(DiscordJob.created.desc()).limit(30)).all()
        return {
            "version": os.getenv("APP_VERSION", "0.1.0"),
            "deployment": os.getenv("DEPLOYMENT_SHA", "unknown"),
            "uptime_seconds": max(0, int(time.time() - app.state.started_at)),
            "resources": {"process_rss_bytes": rss, "process_cpu_seconds": round(
                              resource.getrusage(resource.RUSAGE_SELF).ru_utime +
                              resource.getrusage(resource.RUSAGE_SELF).ru_stime, 2),
                          "container_cpu_limit_cores": cpu_limit,
                          "container_memory_current_bytes": cgroup_memory,
                          "container_memory_limit_bytes": _read_int("/sys/fs/cgroup/memory.max"),
                          "root_disk_free_bytes": shutil.disk_usage("/").free},
            "metrics": {**app.state.metrics, "cache_hits": app.state.cache.hits,
                        "cache_mode": app.state.cache.mode, "provider_health": app.state.providers.health()},
            "users": [{"id": u.id, "username": u.username, "role": u.role, "active": u.active,
                       "must_change_password": u.must_change_password} for u in users],
            "providers": [provider_public(p) for p in providers],
            "provider_candidates": [{"kind": k, "capabilities": sorted(v)} for k, v in
                                    sorted(PROVIDER_CAPABILITIES.items())],
            "schedule": schedule_data,
            "scanner": scanner_metrics,
            "route_catalog_status": ({**route_refresh_row.value,
                                      "priority_route_count": priority_routes,
                                      "scannable_route_count": scannable_routes,
                                      "estimated_priority_cycle_hours": priority_cycle_hours,
                                      "estimated_full_cycle_hours": cycle_hours}
                                     if route_refresh_row else {
                                         "source": "US DOT BTS TranStats T-100 Segment",
                                         "status": "not_imported",
                                         "route_kind": "historical_candidate",
                                         "route_count": counts["candidate_routes"],
                                         "priority_route_count": priority_routes,
                                         "scannable_route_count": scannable_routes,
                                         "estimated_priority_cycle_hours": priority_cycle_hours,
                                         "estimated_full_cycle_hours": cycle_hours}),
            "application_settings": app_settings,
            "scan_runs": [{"id": run.id, "origin": run.origin, "status": run.status,
                           "requested_at": run.requested_at, "started_at": run.started_at,
                           "finished_at": run.finished_at, "scanned": run.scanned,
                           "queued": run.queued, "sent": run.sent, "error_type": run.error_type}
                          for run in runs],
            "route_catalog": [{"id": row.id, "origin": row.origin, "destination": row.destination,
                               "source": row.source, "route_kind": row.route_kind,
                               "last_seen": row.last_seen,
                               "observations": row.observations, "enabled": row.enabled}
                              for row in db.scalars(select(ObservedRoute).order_by(
                                  ObservedRoute.last_seen.desc()).limit(100))],
            "worker": None if not worker else {"status": worker.status, "started_at": worker.started_at,
                                               "heartbeat_at": worker.heartbeat_at,
                                               "last_success_at": worker.last_success_at,
                                               "next_scan_at": worker.next_scan_at},
            "scan_tasks": [{"id": task.id, "source": task.source, "origin": task.origin,
                            "destination": task.destination, "travel_date": task.travel_date,
                            "party": task.party, "priority_tier": task.priority_tier, "state": task.state,
                            "last_checked_at": task.last_checked_at, "updated_at": task.updated_at,
                            "last_failure_code": task.last_failure_code,
                            "provider_diagnostic": task.provider_diagnostic}
                           for task in db.scalars(select(ScanTask).order_by(
                               ScanTask.updated_at.desc()).limit(100))],
            "notifications": {"channels": channels,
                              "ready": {name: runtime_channel_ready(name) for name in
                                        ("discord", "email", "browser_push")}},
            "notification_history": [
                {"id": item.id, "channel": item.channel, "status": item.status,
                 "created_at": item.created_at, "failure_code": item.failure_code}
                for item in deliveries] + [
                {"id": item.id, "channel": "discord", "status": item.state,
                 "created_at": datetime.fromtimestamp(item.created, UTC).isoformat(),
                 "updated_at": item.updated_at, "completed_at": item.completed_at,
                 "failure_code": item.failure_code}
                for item in discord_deliveries],
            "counts": counts,
            "flags": flags,
            "audit": [{"id": item.id, "actor": item.actor, "action": item.action,
                       "target": item.target, "detail": item.detail, "created_at": item.created_at}
                      for item in audit_rows],
                "automated_source_enabled": not app.state.demo,
                "live_provider_enabled": not app.state.demo,
                "active_provider": app.state.provider.name,
        }

    @app.patch("/api/admin/users/{user_id}", dependencies=[Depends(admin)])
    def update_user(user_id: str, update: UserUpdate, db=Depends(db_session)):
        user = db.get(User, user_id, with_for_update=True)
        if not user:
            raise HTTPException(404, "Account not found")
        was_active_admin = user.active and user.role == "admin"
        if update.active is not None:
            user.active = update.active
        if update.role is not None:
            user.role = update.role
        if was_active_admin and (user.role != "admin" or not user.active) and db.scalar(
                select(func.count(User.id)).where(User.role == "admin", User.active.is_(True))) < 1:
            raise HTTPException(409, "Cannot disable or demote the last active administrator")
        audit(db, "user.updated", user.id, {"active": user.active, "role": user.role})
        db.commit()
        return {"id": user.id, "username": user.username, "role": user.role,
                "active": user.active, "must_change_password": user.must_change_password}

    @app.put("/api/admin/users/{user_id}/password", dependencies=[Depends(admin)])
    def reset_user_password(user_id: str, payload: PasswordReset, db=Depends(db_session)):
        user = db.get(User, user_id, with_for_update=True)
        if not user:
            raise HTTPException(404, "Account not found")
        user.password = password_hash(payload.new_password)
        user.must_change_password = False
        db.execute(delete(Session).where(Session.user_id == user.id))
        audit(db, "user.password_reset", user.id, {"username": user.username, "sessions_revoked": True})
        db.commit()
        return {"id": user.id, "password_reset": True, "sessions_revoked": True}

    @app.post("/api/admin/providers", dependencies=[Depends(admin)], status_code=201)
    def save_provider(input: ProviderInput, db=Depends(db_session)):
        if input.enabled:
            raise HTTPException(409, "No authorized runtime adapter is installed; provider remains disabled")
        existing = db.scalar(select(ProviderConfig).where(ProviderConfig.name == input.name))
        if existing is None and db.scalar(select(func.count(ProviderConfig.id))) >= 50:
            raise HTTPException(409, "Provider configuration limit reached")
        if existing is None:
            row = ProviderConfig(id=uuid4().hex, name=input.name, kind=input.kind,
                                 capabilities=input.capabilities,
                                 limits={"requests_per_minute": input.requests_per_minute,
                                         "ttl_seconds": input.ttl_seconds}, options=input.options,
                                 credential_ciphertext=None, enabled=False,
                                 approved_by=input.authorization_reference,
                                 updated_at=datetime.now(UTC).isoformat())
            db.add(row)
        else:
            row = existing
            row.kind, row.capabilities = input.kind, input.capabilities
            row.limits = {"requests_per_minute": input.requests_per_minute, "ttl_seconds": input.ttl_seconds}
            row.options, row.enabled = input.options, False
            row.approved_by, row.updated_at = input.authorization_reference, datetime.now(UTC).isoformat()
        if input.credential is not None:
            raw = input.credential.get_secret_value()
            if raw:
                try:
                    row.credential_ciphertext = encrypt_provider_credential(raw)
                except RuntimeError as exc:
                    raise HTTPException(503, str(exc)) from None
        audit(db, "provider.configured", input.name,
              {"kind": input.kind, "capabilities": input.capabilities, "enabled": False,
               "credential_configured": bool(row.credential_ciphertext)})
        db.commit()
        return provider_public(row)

    @app.delete("/api/admin/providers/{provider_id}", dependencies=[Depends(admin)], status_code=204)
    def remove_provider(provider_id: str, db=Depends(db_session)):
        row = db.get(ProviderConfig, provider_id)
        if not row:
            raise HTTPException(404, "Provider configuration not found")
        audit(db, "provider.removed", row.name, {"kind": row.kind})
        db.delete(row)
        db.commit()

    @app.patch("/api/admin/routes/{route_id}", dependencies=[Depends(admin)])
    def update_route(route_id: str, update: RouteCatalogUpdate, db=Depends(db_session)):
        route = db.get(ObservedRoute, route_id, with_for_update=True)
        if route is None:
            raise HTTPException(404, "Observed route not found")
        route.enabled = update.enabled
        audit(db, "route.catalog.updated", f"{route.origin}-{route.destination}",
              {"source": route.source, "enabled": route.enabled})
        db.commit()
        return {"id": route.id, "origin": route.origin, "destination": route.destination,
                "route_kind": route.route_kind, "enabled": route.enabled}

    @app.post("/api/admin/route-candidates", dependencies=[Depends(admin)])
    def import_route_candidates(batch: RouteCandidateBatch, db=Depends(db_session)):
        pairs = [(route[:3], route[4:]) for route in batch.routes]
        added = record_candidates(db, pairs)
        audit(db, "route.candidates.imported", "operator-supplied", {"routes": added})
        db.commit()
        return {"accepted": added, "route_kind": "candidate",
                "note": "Candidate routes are not confirmed operating service or fare availability."}

    @app.put("/api/admin/schedule", dependencies=[Depends(admin)])
    def update_schedule(settings: ScheduleUpdate, db=Depends(db_session)):
        value = settings.model_dump()
        save_setting(db, "schedule", value)
        audit(db, "schedule.updated", "scheduler", value)
        db.commit()
        return value

    @app.put("/api/admin/application-settings", dependencies=[Depends(admin)])
    def update_application_settings(settings: ApplicationSettings, db=Depends(db_session)):
        value = settings.model_dump()
        save_setting(db, "application_settings", value)
        audit(db, "application.settings.updated", "runtime", value)
        db.commit()
        return value

    @app.get("/api/admin/scans", dependencies=[Depends(admin)])
    def scan_history(db=Depends(db_session)):
        rows = db.scalars(select(ScanRun).order_by(ScanRun.requested_at.desc()).limit(50)).all()
        return [{"id": r.id, "origin": r.origin, "status": r.status,
                 "requested_at": r.requested_at, "started_at": r.started_at,
                 "finished_at": r.finished_at, "scanned": r.scanned,
                 "queued": r.queued, "sent": r.sent, "error_type": r.error_type} for r in rows]

    @app.post("/api/admin/scans", dependencies=[Depends(admin)], status_code=202)
    def request_scan(db=Depends(db_session)):
        pending = db.scalar(select(func.count(ScanRun.id)).where(ScanRun.status.in_(["queued", "running"])))
        if pending:
            raise HTTPException(429, "A scan is already queued or running")
        row = ScanRun(id=uuid4().hex, origin="manual", status="queued",
                      requested_at=datetime.now(UTC).isoformat(), scanned=0, queued=0, sent=0)
        db.add(row)
        audit(db, "scan.requested", row.id, {"origin": "manual"})
        db.commit()
        try:
            if app.state.cache.redis:
                app.state.cache.redis.rpush("farewander:scan:requests", row.id)
        except Exception:
            # Worker also checks the bounded DB queue when Redis is unavailable.
            pass
        return {"id": row.id, "status": row.status, "message": "Queued for the private worker."}

    @app.put("/api/admin/flags", dependencies=[Depends(admin)])
    def update_flags(flags: FlagsUpdate, db=Depends(db_session)):
        value = flags.model_dump()
        save_setting(db, "flags", value)
        app.state.flags, app.state.maintenance = value, flags.maintenance
        audit(db, "flags.updated", "runtime", value)
        db.commit()
        return value

    @app.put("/api/admin/notifications", dependencies=[Depends(admin)])
    def update_notification_channels(update: ChannelFlagsUpdate, db=Depends(db_session)):
        for channel, requested in update.model_dump().items():
            if requested and (not runtime_channel_ready(channel)
                              or os.getenv("NOTIFICATION_EGRESS_ENABLED", "false").lower() != "true"):
                raise HTTPException(409, f"{channel} needs its protected key/configuration and explicit egress overlay")
        value = update.model_dump()
        save_setting(db, "notification_channels", value)
        audit(db, "notifications.updated", "global", value)
        db.commit()
        return {"channels": value, "ready": {c: runtime_channel_ready(c) for c in value}}

    @app.get("/api/admin/audit", dependencies=[Depends(admin)])
    def audit_history(db=Depends(db_session)):
        rows = db.scalars(select(AdminAudit).order_by(AdminAudit.created_at.desc()).limit(100)).all()
        return [{"id": row.id, "actor": row.actor, "action": row.action, "target": row.target,
                 "detail": row.detail, "created_at": row.created_at} for row in rows]

    return app


def _read_int(path):
    try:
        raw = open(path).read().strip()
        return None if raw == "max" else int(raw)
    except (OSError, ValueError):
        return None


app = create_app()
