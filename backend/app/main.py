import os
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.db.postgres import PostgresDB
from app.db.redis import connect_redis, disconnect_redis
from app.db.init_db import init_db
from app.services.avatar_service import read_avatar
from app.services.connection_manager import manager as live_notifications
from app.services.storage_service import check_storage
from app.api.v1.auth import router as auth_router
from app.api.v1.users import router as users_router
from app.api.v1.clinical import router as clinical_router
from app.api.v1.community import router as community_router
from app.api.v1.moderation import router as moderation_router
from app.api.v1.doctors import router as doctor_verification_router
from app.api.v1.verifications import router as verifications_router
from app.api.v1.files import router as files_router
from app.api.v1.requests import router as requests_router
from app.api.v1.connections import router as connections_router
from app.api.v1.messaging import router as messaging_router
from app.api.v1.clinical_observations import router as clinical_observations_router
from app.api.v1.resources import router as resources_router
from app.api.v1.organizations import router as organizations_router
from app.api.v1.events import router as events_router
from app.api.v1.events import user_events_router
from app.api.v1.surveys import router as surveys_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.system import router as system_router, health_router
from app.api.v1.chatbot import router as chatbot_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

from app.core.cron_manager import cron_manager

@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- Startup ---
    logger.info("🚀 Voche Backend Starting up...")
    try:
        await PostgresDB.connect()
        logger.info("Database connected.")
        await init_db()
    except Exception as e:
        logger.exception("Database connection or initialization failed")
    try:
        await connect_redis()
    except Exception as e:
        logger.warning(f"Redis connection failed: {e}")
    await check_storage()
    # Live notifications reach every backend instance through Redis when it is connected
    await live_notifications.start()

    # Start all registered crons
    cron_manager.start()

    yield
    # --- Shutdown ---
    logger.info("🛑 Voche Backend Shutting down...")
    cron_manager.stop()
    await live_notifications.stop()
    await PostgresDB.disconnect()
    await disconnect_redis()

app = FastAPI(
    title=settings.project_name,
    description="Voche Platform API for Clinical Trials & Community",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/api/v1/docs",
    redoc_url="/api/v1/redoc",
    openapi_url="/api/v1/openapi.json",
    redirect_slashes=False
)


@app.get("/static/avatars/{name}", include_in_schema=False)
async def avatar_picture(name: str):
    """Profile pictures, from the file storage. Declared before /static, which would look in a local folder.
    A new picture always gets a new address, so browsers can keep it for a day."""
    picture = await read_avatar(name)
    if picture is None:
        raise HTTPException(status_code=404, detail="Not found")
    data, content_type = picture
    return Response(content=data, media_type=content_type, headers={
        "Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff",
    })


os.makedirs("uploads", exist_ok=True)
app.mount("/static", StaticFiles(directory="uploads"), name="static")

# Dynamic CORS setup including FRONTEND_VAR
cors_origins_list = list(settings.cors_origins)
frontend_env = os.getenv("FRONTEND_VAR") or settings.frontend_var
if frontend_env:
    clean_origin = frontend_env.strip(" '\"").rstrip("/")
    if clean_origin and clean_origin not in cors_origins_list:
        cors_origins_list.append(clean_origin)
        cors_origins_list.append(f"{clean_origin}/")

logger.info(f"🔒 Dynamic CORS Allowed Origins: {cors_origins_list}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # The site reads the file name of downloads such as the audit log export
    expose_headers=["Content-Disposition"],
)

app.include_router(auth_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(clinical_router, prefix="/api/v1")
app.include_router(community_router, prefix="/api/v1")
app.include_router(moderation_router, prefix="/api/v1")
app.include_router(doctor_verification_router, prefix="/api/v1")
app.include_router(verifications_router, prefix="/api/v1")
app.include_router(files_router, prefix="/api/v1")
app.include_router(requests_router, prefix="/api/v1")
app.include_router(connections_router, prefix="/api/v1")
app.include_router(messaging_router, prefix="/api/v1")
app.include_router(clinical_observations_router, prefix="/api/v1")
app.include_router(resources_router, prefix="/api/v1")
app.include_router(organizations_router, prefix="/api/v1")
app.include_router(events_router, prefix="/api/v1")
app.include_router(user_events_router, prefix="/api/v1")
app.include_router(surveys_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(system_router, prefix="/api/v1")
app.include_router(health_router, prefix="/api/v1")
app.include_router(chatbot_router, prefix="/api/v1")


@app.get("/api/v1/", tags=["Status"])
async def root():
    return {
        "message": "Voche Backend API is running",
        "docs_url": "/api/v1/docs", 
        "redoc_url": "/redoc"
    }
