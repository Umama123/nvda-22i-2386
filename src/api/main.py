from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.agent.worker import AutonomousMarketAgent
from src.config import get_settings

settings = get_settings()
agent = AutonomousMarketAgent(settings=settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    agent.start()
    yield
    agent.stop()


app = FastAPI(
    title="NVDA Market Intelligence API",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health")
def health():
    return {"status": "ok", "roll_no": agent.roll_no}


@app.get("/ready")
def ready(response: Response):
    if agent.is_ready():
        return {"ready": True, "model_version": agent.state.get("model_version")}
    response.status_code = 503
    return {"ready": False, "model_version": None}


@app.get("/prediction/latest")
def prediction_latest():
    latest = agent.get_latest_prediction()
    if latest is None:
        raise HTTPException(status_code=404, detail="No prediction attempted yet")
    return latest


@app.get("/metrics")
def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/agent/status")
def agent_status():
    return agent.get_status()