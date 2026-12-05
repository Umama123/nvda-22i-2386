from __future__ import annotations

import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.agent.worker import AutonomousMarketAgent
from src.api.ui import MODAL_HTML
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


class ReplayConfigRequest(BaseModel):
    market_api_url: str
    session_id: str
    market_api_token: str


@app.get("/", response_class=HTMLResponse)
def index_ui():
    return HTMLResponse(content=MODAL_HTML)


@app.post("/configure/replay")
def configure_replay(req: ReplayConfigRequest):
    agent.stop()
    os.environ["DATA_MODE"] = "replay"
    os.environ["MARKET_API_URL"] = req.market_api_url
    os.environ["SESSION_ID"] = req.session_id
    os.environ["MARKET_API_TOKEN"] = req.market_api_token
    agent.settings = get_settings()
    agent.start()
    return {
        "status": "CONNECTED",
        "mode": "replay",
        "market_api_url": req.market_api_url,
        "session_id": req.session_id,
    }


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
