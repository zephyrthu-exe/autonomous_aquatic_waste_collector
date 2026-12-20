
from contextlib import asynccontextmanager

from fastapi import FastAPI

# Import API routers
from app.api.images import router as images_router
from app.api.telemetry import router as telemetry_router
from app.api.commands import router as commands_router

# Import database initialization
from app.database.models import initialize_database


# ===================================
# APPLICATION LIFESPAN
# ===================================

@asynccontextmanager
async def lifespan(app: FastAPI):

    initialize_database()

    print("Database initialized successfully.")

    yield

    print("Aquatic Waste Collection Server shutting down.")


# ===================================
# APPLICATION CONFIGURATION
# ===================================

app = FastAPI(

    title="Aquatic Waste Collection API",

    version="1.0.0",

    lifespan=lifespan

)


# ===================================
# REGISTER API ROUTERS
# ===================================

app.include_router(images_router)

app.include_router(telemetry_router)

app.include_router(commands_router)


# ===================================
# ROOT ENDPOINT
# ===================================

@app.get("/")
def root():

    return {
        "message": "Aquatic Waste Collection Server",
        "status": "running"
    }


# ===================================
# HEALTH CHECK
# ===================================

@app.get("/api/v1/health")
def health_check():

    return {
        "status": "online"
    }
