import asyncio
import logging
from contextlib import asynccontextmanager, suppress

import sqlalchemy
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import (
    admin_router,
    audit_router,
    auth_router,
    consents_router,
    demo_router,
    licence_router,
    medical_router,
    patients_router,
    research_router,
    telemedicine_router,
)
from app.config import settings
from app.database import async_session, engine, init_db
from app.middleware.logging import JSONLogMiddleware
from app.middleware.metrics import MetricsMiddleware, metrics_endpoint
from app.middleware.rate_limit import RateLimitMiddleware
from app.middleware.request_id import RequestIDMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.models import research  # noqa: F401 - register research models
from app.services import licensing
from app.services.teos_anchor import process_anchor_queue

logger = logging.getLogger("unitycare")


async def _anchor_worker():
    while True:
        try:
            await process_anchor_queue(async_session)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("TEOS anchor queue iteration failed")
        await asyncio.sleep(10)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # A database outage must not stop the ASGI app from starting: /health and
    # /ready then report 503 instead of every route (including /status) 500ing,
    # and the traceback lands in the logs.
    try:
        await init_db()
    except Exception:
        logger.exception("Database initialization failed; starting in degraded mode")
    # Offline licence check. Refuses to start outside the grace period; the
    # result, including a pass, is written to the audit log. A database outage
    # must not turn this into a hard crash, or degraded mode never happens.
    try:
        await licensing.verify_at_startup(async_session)
    except licensing.LicenceError:
        raise
    except Exception:
        logger.exception("Licence check could not run; starting in degraded mode")
    worker = asyncio.create_task(_anchor_worker(), name="teos-anchor-worker") if settings.teos_rpc_url else None
    licence_worker = (
        asyncio.create_task(licensing.run_daily_checks(async_session), name="licence-check-worker")
        if licensing.enforcement_enabled(settings)
        else None
    )
    try:
        if settings.otel_exporter_otlp_endpoint:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            provider = TracerProvider()
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)))
            trace.set_tracer_provider(provider)
        yield
    finally:
        if worker:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
        if licence_worker:
            licence_worker.cancel()
            with suppress(asyncio.CancelledError):
                await licence_worker
        await engine.dispose()


_is_prod = settings.environment.strip().lower() in {'production', 'prod'}

app = FastAPI(
    title="UnityCare — Healthcare Trust Infrastructure",
    description="Healthcare Identity, Consent, and Interoperability Platform — by Elmahrosa International",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
)
app.add_middleware(RequestIDMiddleware)
app.add_middleware(JSONLogMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                   allow_headers=["Authorization", "Content-Type", "Accept", "X-Requested-With", "X-Request-Id"])
app.add_middleware(RateLimitMiddleware, max_requests=settings.rate_limit_per_minute, redis_url=settings.redis_url)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(MetricsMiddleware)

for router in (auth_router, patients_router, consents_router, audit_router, admin_router, medical_router, research_router, telemedicine_router, licence_router, demo_router):
    app.include_router(router, prefix="/api/v1")


@app.get("/health")
async def health():
    try:
        async with engine.connect() as conn:
            await conn.execute(sqlalchemy.text("SELECT 1"))
        return {"status": "healthy", "database": "connected", "app": settings.app_name}
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unhealthy", "database": "disconnected"})


@app.get("/ready")
async def ready():
    try:
        async with engine.connect() as conn:
            await conn.execute(sqlalchemy.text("SELECT 1"))
        if settings.redis_url:
            import redis.asyncio as aioredis
            client = aioredis.from_url(settings.redis_url, socket_connect_timeout=2)
            try:
                await client.ping()
            finally:
                await client.aclose()
        return {"ready": True, "database": "connected", "redis": "connected"}
    except Exception:
        return JSONResponse(status_code=503, content={"ready": False})


@app.get("/status")
async def status():
    return {"app": settings.app_name, "version": "1.0.0", "environment": settings.environment}


@app.get("/version")
async def version():
    return {"app": settings.app_name, "version": "1.0.0", "framework": "FastAPI", "python": "3.12"}


@app.get("/metrics")
async def metrics(request: Request):
    if _is_prod:
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    return await metrics_endpoint(request)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


try:
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    FastAPIInstrumentor.instrument_app(app)
except Exception:
    logger.exception("OpenTelemetry instrumentation unavailable")
