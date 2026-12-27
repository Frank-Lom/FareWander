import hmac
import json
import logging
import os
import secrets
import time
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
from .discord import DiscordSettings, cipher, protect, schedule
from .matching import ranked_trips
from .models import AIRPORTS, Search, SearchResponse, WishInput
from .notifications import preview
from .providers import FixtureProvider
from .provider_pool import Capabilities, ProviderPool, Source
from .security import Credentials, password_hash, password_valid, token_hash
from .storage import AlertEvent, DiscordChannel, DiscordJob, FareObservation, Session, User, Wish, make_database

logger = logging.getLogger("farewander")


def create_app(database_url=None):
    if os.getenv("FARE_PROVIDER", "fixture") != "fixture":
        raise RuntimeError("Only the fixture provider is authorized for this deployment")
    app = FastAPI(title="FareWander demo API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    engine, sessions = make_database(database_url)
    app.state.engine, app.state.sessions = engine, sessions
    app.state.cache = SearchCache(os.getenv("REDIS_URL"))
    app.state.provider = FixtureProvider()
    app.state.providers = ProviderPool(app.state.cache, [
        Source(app.state.provider, Capabilities(frozenset({"pass", "paid"}), True, 0, 120, True))
    ])
    app.state.metrics = {"searches": 0, "errors": 0, "provider_calls": 0, "provider_failures": 0, "last_success": None}
    buckets, rate_lock = OrderedDict(), Lock()

    @app.middleware("http")
    async def controls(request: Request, call_next):
        started = time.monotonic()
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            allowed = os.getenv("PUBLIC_ORIGIN", "http://127.0.0.1:3180").rstrip("/")
            if origin and origin != allowed:
                return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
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
                                "status": response.status_code, "duration_ms": round((time.monotonic() - started) * 1000)}))
        return response

    def db_session():
        with sessions() as db:
            yield db

    def current_user(request: Request, db=Depends(db_session)):
        session = db.get(Session, token_hash(request.cookies.get("fw_session", "")))
        if not session or session.expires <= int(time.time()):
            raise HTTPException(401, "Sign in required")
        if request.method not in {"GET", "HEAD", "OPTIONS"} and not hmac.compare_digest(request.headers.get("x-csrf-token", ""), session.csrf):
            raise HTTPException(403, "Invalid CSRF token")
        return session

    def admin(request: Request):
        expected = os.getenv("ADMIN_TOKEN", "")
        if len(expected) < 32 or not hmac.compare_digest(request.headers.get("authorization", ""), f"Bearer {expected}"):
            raise HTTPException(401, "Admin authentication required")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": "demo", "live_enabled": False}

    @app.get("/api/ready")
    def ready(db=Depends(db_session)):
        db.execute(text("SELECT 1"))
        # Check schema as well as connectivity.
        db.execute(select(User.id).limit(1))
        db.execute(select(FareObservation.id).limit(1))
        db.execute(select(DiscordChannel.user_id).limit(1))
        return {"status": "ready", "mode": "demo"}

    @app.get("/api/airports")
    def airports():
        return {"airports": AIRPORTS, "note": "Example presets only; arbitrary IATA codes accepted. Fixture coverage is limited."}

    def search_results(query):
        key = app.state.providers.key(query)
        cached = app.state.cache.get(key)
        if cached is not None:
            return {**cached, "cache": "hit", "cache_backend": app.state.cache.mode}
        observations, unavailable = app.state.providers.observe(query, demo=True)
        app.state.metrics["provider_calls"] += sum(not item.cached for item in observations) + len(unavailable)
        app.state.metrics["provider_failures"] += len(unavailable)
        if not observations:
            raise HTTPException(503, "Fixture provider unavailable; retry later")
        days = {query.start_date + timedelta(days=i): {"matches": 0, "complete": 0,
                "pass_matches": 0, "prices": {}}
                for i in range((query.end_date - query.start_date).days + 1)}
        trips, count = ranked_trips(query, [q for item in observations for q in item.quotes],
                                    limit=200, calendar=days)
        now = datetime.now(UTC).isoformat()
        result = {"demo": True, "bookable": False, "source": "fixture", "retrieved_at": now,
                  "cache_ttl_seconds": app.state.cache.ttl, "total_matches": count,
                  "truncated": count > len(trips), "trips": [t.model_dump(mode="json") for t in trips],
                  "calendar": [{"date": day.isoformat(), **data} for day, data in days.items()],
                  "provider_status": [{"source": item.source, "fetched_at": item.fetched_at,
                                       "expires_at": item.expires_at} for item in observations],
                  "unavailable_sources": unavailable,
                  "notice": "DEMO — synthetic examples, not live or bookable fares. Unknown fees are not zero."}
        if not unavailable:
            app.state.cache.put(key, result)
        app.state.metrics["last_success"] = now
        return {**result, "cache": "miss", "cache_backend": app.state.cache.mode}

    @app.post("/api/search", response_model=SearchResponse)
    def search(query: Search):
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
        user = User(id=uuid4().hex, username=credentials.username.lower(), password=password_hash(credentials.password))
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "Username unavailable") from None
        return issue_session(user, db, response)

    @app.post("/api/auth/login")
    def login(credentials: Credentials, response: Response, db=Depends(db_session)):
        user = db.scalar(select(User).where(User.username == credentials.username.lower()))
        # Run scrypt for unknown users too, reducing username timing differences.
        valid = password_valid(credentials.password, user.password if user else password_hash("dummy-password"))
        if not user or not valid:
            raise HTTPException(401, "Invalid username or password")
        return issue_session(user, db, response)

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
        return {"wishes": [{"id": w.id, **w.payload, "created_at": w.created_at} for w in wishes], "mode": "demo"}

    @app.post("/api/wishes", status_code=201)
    def save_wish(payload: WishInput, session=Depends(current_user), db=Depends(db_session)):
        if db.scalar(select(func.count(Wish.id)).where(Wish.user_id == session.user_id)) >= 30:
            raise HTTPException(409, "Maximum 30 wishes per account")
        wish = Wish(id=uuid4().hex, user_id=session.user_id, payload=payload.model_dump(mode="json"))
        db.add(wish)
        db.commit()
        return {"id": wish.id, **wish.payload, "mode": "demo"}

    def owned(wish_id, session, db):
        wish = db.get(Wish, wish_id)
        if not wish or wish.user_id != session.user_id:
            raise HTTPException(404, "Wish not found")
        return wish

    @app.get("/api/wishes/{wish_id}")
    def get_wish(wish_id: str, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        return {"id": wish.id, **wish.payload, "mode": "demo"}

    @app.put("/api/wishes/{wish_id}")
    def update_wish(wish_id: str, payload: WishInput, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        wish.payload = payload.model_dump(mode="json")
        db.commit()
        return {"id": wish.id, **wish.payload, "mode": "demo"}

    @app.delete("/api/wishes/{wish_id}", status_code=204)
    def remove_wish(wish_id: str, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        db.execute(delete(AlertEvent).where(AlertEvent.wish_id == wish_id))
        db.delete(wish)
        db.commit()

    @app.get("/api/wishes/{wish_id}/preview")
    def alert_preview(wish_id: str, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        query = WishInput.model_validate(wish.payload).search
        trips, _ = ranked_trips(query, app.state.provider.search(query), limit=3)
        return {"demo": True, "delivery": "disabled", "alerts": [preview(t) for t in trips[:3]]}

    @app.get("/api/wishes/{wish_id}/history")
    def fare_history(wish_id: str, session=Depends(current_user), db=Depends(db_session)):
        wish = owned(wish_id, session, db)
        return history_for(db, WishInput.model_validate(wish.payload).search)

    @app.get("/api/discord")
    def discord_status(session=Depends(current_user), db=Depends(db_session)):
        channel = db.get(DiscordChannel, session.user_id)
        return {"enabled": cipher() is not None, "configured": channel is not None,
                "status": channel.status if channel else None,
                "cooldown_minutes": channel.cooldown_minutes if channel else 30}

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
        db.execute(delete(DiscordChannel).where(DiscordChannel.user_id == session.user_id))
        db.commit()

    @app.post("/api/discord/test", status_code=202)
    def test_discord(session=Depends(current_user), db=Depends(db_session)):
        if cipher() is None:
            raise HTTPException(503, "Discord delivery is disabled")
        channel = db.get(DiscordChannel, session.user_id, with_for_update=True)
        if not channel:
            raise HTTPException(404, "Configure a Discord webhook first")
        if not schedule(db, channel, datetime.now(UTC), "FareWander DEMO · Discord notification test."):
            raise HTTPException(429, "Wait at least one minute between test notifications")
        return {"status": "queued"}

    @app.delete("/api/account", status_code=204)
    def delete_account(response: Response, session=Depends(current_user), db=Depends(db_session)):
        wish_ids = select(Wish.id).where(Wish.user_id == session.user_id)
        db.execute(delete(AlertEvent).where(AlertEvent.wish_id.in_(wish_ids)))
        db.execute(delete(Wish).where(Wish.user_id == session.user_id))
        db.execute(delete(Session).where(Session.user_id == session.user_id))
        db.execute(delete(DiscordJob).where(DiscordJob.user_id == session.user_id))
        db.execute(delete(DiscordChannel).where(DiscordChannel.user_id == session.user_id))
        db.execute(delete(User).where(User.id == session.user_id))
        db.commit()
        response.delete_cookie("fw_session", path="/api")

    @app.get("/api/admin/diagnostics", dependencies=[Depends(admin)])
    def diagnostics(db=Depends(db_session)):
        return {"provider": app.state.provider.health(), "providers": app.state.providers.health(), "metrics": app.state.metrics,
                "cache": {"backend": app.state.cache.mode, "hits": app.state.cache.hits, "ttl_seconds": app.state.cache.ttl},
                "database": "connected" if db.scalar(text("SELECT 1")) else "unavailable",
                "scanning": {"live_enabled": False, "interval_seconds": 1800, "max_wishes_per_run": 30,
                             "delivery": "discord_opt_in" if cipher() else "demo_outbox_only", "outbox_events": db.scalar(select(func.count(AlertEvent.id)))},
                "retention": {"sessions_days": 7, "outbox_days": 30},
                "limitations": ["No live provider", "Single-worker API rate limits"]}

    return app


app = create_app()
