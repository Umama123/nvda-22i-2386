from __future__ import annotations

import copy
import json
from pathlib import Path
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from src.agent.worker import AutonomousMarketAgent
from src.api.main import app
from src.config import Settings
from src.data.ingest import file_sha256
from src.data.validate import canonical_bars_sha256, validate_bars
from src.ml.drift import detect_drift
from src.ml.features import FEATURE_COLUMNS, build_features, build_supervised_dataset
from src.ml.train import train_and_evaluate


def _make_synthetic_bars(n: int = 180, start_price: float = 100.0, drift: bool = False) -> list[dict]:
    rng = np.random.default_rng(42 if not drift else 999)
    dates = pd.bdate_range("2024-01-02", periods=n).strftime("%Y-%m-%d").tolist()
    bars = []
    price = start_price
    for i, d in enumerate(dates):
        if drift and i >= n - 25:
            ret = float(rng.normal(0.06, 0.08))
            vol = int(rng.integers(900_000_000, 1_500_000_000))
        else:
            ret = float(rng.normal(0.001, 0.015))
            vol = int(rng.integers(150_000_000, 260_000_000))
        open_p = round(price, 4)
        close_p = round(max(1.0, price * (1.0 + ret)), 4)
        high_p = round(max(open_p, close_p) * 1.01, 4)
        low_p = round(min(open_p, close_p) * 0.99, 4)
        bars.append(
            {
                "date": d,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": vol,
            }
        )
        price = close_p
    return bars


# 1. Data quality & validation invariants
def test_data_quality_validation():
    good = _make_synthetic_bars(10)
    ok, errs, clean = validate_bars(good)
    assert ok is True
    assert errs == []
    assert len(clean) == 10

    # Negative volume
    bad_vol = copy.deepcopy(good)
    bad_vol[3]["volume"] = -50
    ok_v, errs_v, _ = validate_bars(bad_vol)
    assert ok_v is False
    assert any("negative volume" in e for e in errs_v)

    # Null close
    bad_null = copy.deepcopy(good)
    bad_null[2]["close"] = None
    ok_n, _, _ = validate_bars(bad_null)
    assert ok_n is False

    # Duplicate date
    bad_dup = copy.deepcopy(good)
    bad_dup[4]["date"] = bad_dup[3]["date"]
    ok_d, errs_d, _ = validate_bars(bad_dup)
    assert ok_d is False
    assert any("duplicate date" in e for e in errs_d)

    # High < close violation
    bad_hl = copy.deepcopy(good)
    bad_hl[1]["high"] = bad_hl[1]["close"] - 5.0
    ok_h, _, _ = validate_bars(bad_hl)
    assert ok_h is False


# 2. Temporal & future-label leakage test
def test_no_future_leakage():
    bars = _make_synthetic_bars(60)
    df1 = pd.DataFrame(bars)
    feats1 = build_features(df1)

    # Mutate the final row t = T heavily; features at t = T - 1 must remain identical
    df2 = df1.copy()
    df2.loc[df2.index[-1], "close"] = 999999.0
    df2.loc[df2.index[-1], "high"] = 1000000.0
    df2.loc[df2.index[-1], "volume"] = 9_999_999_999
    feats2 = build_features(df2)

    t_minus_1 = len(df1) - 2
    for col in FEATURE_COLUMNS:
        assert np.isclose(feats1.loc[t_minus_1, col], feats2.loc[t_minus_1, col], atol=1e-12)

    # Supervised dataset must exclude final row t = T (unknown next-day target)
    X, y, dates = build_supervised_dataset(df1)
    assert df1["date"].iloc[-1] not in set(dates)
    assert len(X) == len(y) == len(dates)


# 3. Prediction & abstention contract + API endpoints
def test_prediction_contract_and_endpoints(tmp_path: Path):
    bars = _make_synthetic_bars(180)
    df = pd.DataFrame(bars)
    csv_path = tmp_path / "nvda.csv"
    df.to_csv(csv_path, index=False)
    model_dir = tmp_path / "models"
    evidence_dir = tmp_path / "evidence"

    res = train_and_evaluate(
        bars_df=df,
        model_dir=model_dir,
        evidence_dir=evidence_dir,
        dataset_sha256=file_sha256(csv_path),
        tracking_uri=f"sqlite:///{(tmp_path / 'mlflow.db').resolve()}",
    )
    assert res["status"] == "PROMOTED"

    settings = Settings(
        roll_no="22i-2386",
        data_mode="offline",
        dataset_path=str(csv_path),
        model_dir=str(model_dir),
        evidence_path=str(evidence_dir),
    )
    local_agent = AutonomousMarketAgent(settings=settings)
    assert local_agent.is_ready() is True

    # Valid event -> PREDICTED envelope
    pred = local_agent.process_event_snapshot(
        session_id="test-sess",
        event_id="evt-0001",
        as_of=bars[-1]["date"],
        target_date="2024-09-12",
        raw_bars=bars,
    )
    assert pred["schema_version"] == "1.0"
    assert pred["roll_no"] == "22i-2386"
    assert pred["status"] == "PREDICTED"
    assert pred["direction"] in ("UP", "DOWN")
    assert 0.0 <= pred["probability_up"] <= 1.0
    assert pred["trained_through"] <= pred["as_of"]
    assert pred["data_sha256"] == canonical_bars_sha256(bars)

    # Malformed event -> ABSTAINED with INVALID_DATA
    bad_bars = copy.deepcopy(bars)
    bad_bars[-1]["volume"] = -10
    abstain = local_agent.process_event_snapshot(
        session_id="test-sess",
        event_id="evt-0002",
        as_of="2024-09-12",
        target_date="2024-09-13",
        raw_bars=bad_bars,
    )
    assert abstain["status"] == "ABSTAINED"
    assert abstain["direction"] is None
    assert abstain["probability_up"] is None
    assert abstain["reason_code"] == "INVALID_DATA"

    # FastAPI endpoints smoke check
    client = TestClient(app)
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["roll_no"] == "22i-2386"
    assert client.get("/metrics").status_code == 200
    assert client.get("/agent/status").status_code == 200


# 4. Duplicate & idempotence handling
def test_duplicate_event_idempotence(tmp_path: Path):
    bars = _make_synthetic_bars(180)
    df = pd.DataFrame(bars)
    csv_path = tmp_path / "nvda.csv"
    df.to_csv(csv_path, index=False)
    model_dir = tmp_path / "models"
    evidence_dir = tmp_path / "evidence"

    train_and_evaluate(
        bars_df=df,
        model_dir=model_dir,
        evidence_dir=evidence_dir,
        dataset_sha256=file_sha256(csv_path),
        tracking_uri=f"sqlite:///{(tmp_path / 'mlflow.db').resolve()}",
    )
    settings = Settings(
        roll_no="22i-2386",
        data_mode="offline",
        dataset_path=str(csv_path),
        model_dir=str(model_dir),
        evidence_path=str(evidence_dir),
    )
    local_agent = AutonomousMarketAgent(settings=settings)

    first = local_agent.process_event_snapshot(
        session_id="dup-sess",
        event_id="evt-dup-1",
        as_of=bars[-1]["date"],
        target_date="2024-09-12",
        raw_bars=bars,
    )
    second = local_agent.process_event_snapshot(
        session_id="dup-sess",
        event_id="evt-dup-1",
        as_of=bars[-1]["date"],
        target_date="2024-09-12",
        raw_bars=bars,
    )
    assert first == second
    lines = (evidence_dir / "predictions.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1


# 5. Drift detection + Retraining Promotion & Rejection Gate
def test_drift_and_retrain_promotion_rejection(tmp_path: Path):
    clean_bars = _make_synthetic_bars(180, drift=False)
    df_clean = pd.DataFrame(clean_bars)
    csv_path = tmp_path / "nvda.csv"
    df_clean.to_csv(csv_path, index=False)
    model_dir = tmp_path / "models"
    evidence_dir = tmp_path / "evidence"
    uri = f"sqlite:///{(tmp_path / 'mlflow.db').resolve()}"

    init_res = train_and_evaluate(
        bars_df=df_clean,
        model_dir=model_dir,
        evidence_dir=evidence_dir,
        dataset_sha256=file_sha256(csv_path),
        tracking_uri=uri,
        trigger_reason="initial",
    )
    assert init_res["status"] == "PROMOTED"
    assert init_res["manifest"]["model_version"] == "nvda-v1"

    # Drift detection on shifted regime
    drifted_bars = _make_synthetic_bars(180, drift=True)
    drift_res = detect_drift(pd.DataFrame(drifted_bars))
    assert drift_res["drift_detected"] is True

    # Corrupted candidate must be REJECTED and nvda-v1 preserved
    rej_res = train_and_evaluate(
        bars_df=pd.DataFrame(drifted_bars),
        model_dir=model_dir,
        evidence_dir=evidence_dir,
        dataset_sha256="shifted-hash",
        tracking_uri=uri,
        trigger_reason="bad_candidate_test",
        force_bad_candidate=True,
    )
    assert rej_res["status"] == "REJECTED"
    active_manifest = json.loads((model_dir / "model_manifest.json").read_text(encoding="utf-8"))
    assert active_manifest["model_version"] == "nvda-v1"