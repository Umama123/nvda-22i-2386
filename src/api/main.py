from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from src.agent.client import CentralMarketClient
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
    new_settings = get_settings()
    new_settings.data_mode = "replay"
    new_settings.market_api_url = req.market_api_url
    new_settings.session_id = req.session_id
    new_settings.market_api_token = req.market_api_token
    agent.settings = new_settings
    agent.client = CentralMarketClient(base_url=req.market_api_url, token=req.market_api_token)
    agent.state["state"] = "LISTENING"
    agent.start()
    return {
        "status": "CONNECTED",
        "mode": "replay",
        "market_api_url": req.market_api_url,
        "session_id": req.session_id,
    }


@app.get("/predictions/recent")
def predictions_recent():
    p_file = Path(agent.settings.evidence_path) / "predictions.jsonl"
    if not p_file.exists():
        return []
    items = []
    for line in p_file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        pl = rec.get("payload") or {}
        rcpt = rec.get("receipt") or {}
        items.append({
            "event_id": pl.get("event_id") or rec.get("event_id"),
            "as_of": pl.get("as_of"),
            "target_date": pl.get("target_date"),
            "status": pl.get("status"),
            "direction": pl.get("direction"),
            "probability_up": pl.get("probability_up"),
            "model_version": pl.get("model_version"),
            "drift_detected": pl.get("drift_detected", False),
            "receipt": (rcpt.get("receipt_id")[:12] + "...") if rcpt.get("receipt_id") else ("FAILED" if rec.get("error") else "PENDING"),
        })
    return list(reversed(items[-25:]))


@app.get("/health")
def health():
    return {"status": "ok", "roll_no": str(agent.roll_no).strip()}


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
    st = agent.get_status()
    st["market_api_url"] = os.getenv("MARKET_API_URL", "")
    st["session_id"] = os.getenv("SESSION_ID", "")
    return st
