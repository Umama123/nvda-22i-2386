from __future__ import annotations

import argparse
import hashlib
import json
import os
import pickle
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import mlflow
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.config import get_settings
from src.data.ingest import file_sha256
from src.ml.features import FEATURE_COLUMNS, build_supervised_dataset


def _compute_metrics(y_true: np.ndarray, probs: np.ndarray) -> Dict[str, float]:
    preds = (probs > 0.5).astype(int)
    metrics: Dict[str, float] = {
        "brier_score": float(brier_score_loss(y_true, probs)),
        "accuracy": float(accuracy_score(y_true, preds)),
    }
    if len(np.unique(y_true)) > 1:
        metrics["balanced_accuracy"] = float(balanced_accuracy_score(y_true, preds))
        metrics["roc_auc"] = float(roc_auc_score(y_true, probs))
    else:
        metrics["balanced_accuracy"] = metrics["accuracy"]
        metrics["roc_auc"] = 0.5
    return metrics


def _build_baseline_pipeline() -> Pipeline:
    return Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(C=0.5, max_iter=500, random_state=42)),
        ]
    )


def _build_primary_pipeline(n_samples: int) -> CalibratedClassifierCV:
    base = HistGradientBoostingClassifier(
        max_iter=120,
        learning_rate=0.05,
        max_depth=3,
        min_samples_leaf=15,
        l2_regularization=1.0,
        random_state=42,
    )
    n_splits = min(4, max(2, n_samples // 40))
    cv = TimeSeriesSplit(n_splits=n_splits)
    return CalibratedClassifierCV(estimator=base, method="sigmoid", cv=cv)


def train_and_evaluate(
    bars_df: pd.DataFrame,
    model_dir: Path,
    evidence_dir: Path,
    dataset_sha256: str,
    tracking_uri: Optional[str] = None,
    trigger_reason: str = "initial_training",
    force_bad_candidate: bool = False,
) -> Dict[str, Any]:
    """
    Train baseline and primary calibrated models, log to MLflow, evaluate on
    chronological holdout, and apply promotion gate against incumbent model.
    """
    settings = get_settings()
    model_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    X, y, dates = build_supervised_dataset(bars_df)
    n_total = len(X)
    if n_total < settings.min_train_rows:
        return {
            "status": "BLOCKED",
            "reason": f"Insufficient labeled rows ({n_total} < {settings.min_train_rows})",
            "n_rows": n_total,
        }

    split_idx = int(n_total * 0.75)
    if (n_total - split_idx) < settings.min_holdout_rows:
        split_idx = n_total - settings.min_holdout_rows

    X_train, y_train = X.iloc[:split_idx], y.iloc[:split_idx]
    X_val, y_val = X.iloc[split_idx:], y.iloc[split_idx:]
    trained_through = str(dates.iloc[-1])

    # Configure MLflow (fallback cleanly to local file store if tracking server unreachable)
    effective_uri = tracking_uri or settings.mlflow_tracking_uri
    if effective_uri.startswith("http"):
        try:
            import urllib.request
            urllib.request.urlopen(effective_uri, timeout=1.5)
        except Exception:
            effective_uri = f"sqlite:///{(Path.cwd() / 'mlflow.db').resolve()}"
    mlflow.set_tracking_uri(effective_uri)
    mlflow.set_experiment("nvda-market-intelligence")

    # 1. Baseline Run
    with mlflow.start_run(run_name=f"baseline-logreg-{trigger_reason}") as base_run:
        baseline_model = _build_baseline_pipeline()
        baseline_model.fit(X_train, y_train)
        base_probs = baseline_model.predict_proba(X_val)[:, 1]
        base_metrics = _compute_metrics(y_val.to_numpy(), base_probs)
        mlflow.log_params({"model_family": "LogisticRegression", "trigger": trigger_reason, "n_train": len(X_train)})
        mlflow.log_metrics({f"val_{k}": v for k, v in base_metrics.items()})
        base_run_id = base_run.info.run_id

    # 2. Primary Candidate Run
    with mlflow.start_run(run_name=f"candidate-hgb-cal-{trigger_reason}") as cand_run:
        if force_bad_candidate:
            # Deliberately inverted/corrupted probabilities for promotion-gate rejection testing
            cand_model = _build_baseline_pipeline()
            cand_model.fit(X_train, 1 - y_train)
        else:
            cand_model = _build_primary_pipeline(len(X_train))
            cand_model.fit(X_train, y_train)

        cand_probs = cand_model.predict_proba(X_val)[:, 1]
        cand_metrics = _compute_metrics(y_val.to_numpy(), cand_probs)

        mlflow.log_params(
            {
                "model_family": "CalibratedHistGradientBoosting" if not force_bad_candidate else "CorruptedBaseline",
                "trigger": trigger_reason,
                "n_train": len(X_train),
                "n_val": len(X_val),
                "trained_through": trained_through,
                "dataset_sha256": dataset_sha256,
            }
        )
        mlflow.log_metrics({f"val_{k}": v for k, v in cand_metrics.items()})
        cand_run_id = cand_run.info.run_id

        # Refit winning candidate architecture on full available labeled data <= trained_through
        if force_bad_candidate:
            final_estimator = _build_baseline_pipeline()
            final_estimator.fit(X, 1 - y)
        else:
            final_estimator = _build_primary_pipeline(len(X))
            final_estimator.fit(X, y)

        manifest_path = model_dir / "model_manifest.json"
        incumbent_manifest: Optional[Dict[str, Any]] = None
        if manifest_path.exists():
            incumbent_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        # Promotion Gate Check
        probs_valid = bool(np.all(np.isfinite(cand_probs)) and np.all((cand_probs >= 0.0) & (cand_probs <= 1.0)))
        incumbent_brier = (
            float(incumbent_manifest["validation_metrics"]["brier_score"])
            if incumbent_manifest and "validation_metrics" in incumbent_manifest
            else 1.0
        )
        gate_passed = probs_valid and (cand_metrics["brier_score"] <= incumbent_brier + 1e-6)

        if not gate_passed:
            mlflow.set_tag("promotion_decision", "REJECTED")
            return {
                "status": "REJECTED",
                "trigger_reason": trigger_reason,
                "candidate_metrics": cand_metrics,
                "incumbent_brier": incumbent_brier,
                "incumbent_version": incumbent_manifest.get("model_version") if incumbent_manifest else None,
                "mlflow_run_id": cand_run_id,
                "baseline_run_id": base_run_id,
            }

        prev_num = 0
        if incumbent_manifest and "model_version" in incumbent_manifest:
            try:
                prev_num = int(str(incumbent_manifest["model_version"]).split("-v")[-1])
            except ValueError:
                prev_num = 1
        new_version = f"nvda-v{prev_num + 1}"
        artifact_file = model_dir / f"{new_version}.pkl"

        bundle = {
            "model": final_estimator,
            "feature_columns": FEATURE_COLUMNS,
            "model_version": new_version,
            "trained_through": trained_through,
            "reference_features": X[FEATURE_COLUMNS].tail(120).to_dict(orient="list"),
        }
        with artifact_file.open("wb") as f:
            pickle.dump(bundle, f)

        # Also save active pointer copy
        active_file = model_dir / "active_model.pkl"
        with active_file.open("wb") as f:
            pickle.dump(bundle, f)

        model_hash = file_sha256(artifact_file)
        new_manifest = {
            "model_version": new_version,
            "model_path": str(artifact_file),
            "active_model_path": str(active_file),
            "model_sha256": model_hash,
            "trained_through": trained_through,
            "dataset_sha256": dataset_sha256,
            "dvc_revision": "data/nvda.csv.dvc",
            "mlflow_run_id": cand_run_id,
            "baseline_run_id": base_run_id,
            "trigger_reason": trigger_reason,
            "promoted_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "validation_metrics": cand_metrics,
            "baseline_metrics": base_metrics,
            "previous_model_version": incumbent_manifest.get("model_version") if incumbent_manifest else None,
        }

        manifest_path.write_text(json.dumps(new_manifest, indent=2), encoding="utf-8")
        (evidence_dir / "model_manifest.json").write_text(json.dumps(new_manifest, indent=2), encoding="utf-8")
        mlflow.log_artifact(str(artifact_file))
        mlflow.log_artifact(str(manifest_path))
        mlflow.set_tag("promotion_decision", "PROMOTED")

        return {
            "status": "PROMOTED",
            "manifest": new_manifest,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train and evaluate NVDA forecasting models")
    parser.add_argument("--data", type=Path, default=Path("data/nvda.csv"))
    parser.add_argument("--model-dir", type=Path, default=Path("models"))
    parser.add_argument("--evidence-dir", type=Path, default=Path("evidence"))
    args = parser.parse_args()

    df = pd.read_csv(args.data)
    d_hash = file_sha256(args.data)
    res = train_and_evaluate(df, args.model_dir, args.evidence_dir, d_hash)
    print(json.dumps(res, indent=2))