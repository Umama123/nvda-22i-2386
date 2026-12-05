from __future__ import annotations

from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd
from scipy.stats import ks_2samp

from src.config import get_settings
from src.ml.features import build_features

MONITORED_FEATURES = ["ret_1d", "vol_20d", "vol_zscore_20d"]


def detect_drift(
    bars_df: pd.DataFrame,
    reference_features: Optional[Dict[str, List[float]]] = None,
    matured_outcomes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Evaluate covariate (feature) drift via two-sample KS test and concept/calibration
    drift via rolling Brier score and mean probability bias on matured labels.
    """
    settings = get_settings()
    window = settings.drift_window

    feat_df = build_features(bars_df).dropna(subset=MONITORED_FEATURES)
    if len(feat_df) < window * 2:
        return {
            "drift_detected": False,
            "reason": "insufficient_history_for_drift",
            "window": window,
            "available_rows": len(feat_df),
        }

    recent_df = feat_df.tail(window)
    feature_stats: Dict[str, Any] = {}
    covariate_drift = False
    max_ks = 0.0

    for col in MONITORED_FEATURES:
        recent_vals = recent_df[col].to_numpy(dtype=float)
        if reference_features and col in reference_features and len(reference_features[col]) >= window:
            ref_vals = np.asarray(reference_features[col], dtype=float)
        else:
            ref_vals = feat_df.iloc[:-window].tail(120)[col].to_numpy(dtype=float)

        ks_res = ks_2samp(ref_vals, recent_vals)
        stat = float(ks_res.statistic)
        pval = float(ks_res.pvalue)
        triggered = bool(stat > settings.ks_stat_threshold and pval < settings.ks_pvalue_threshold)
        max_ks = max(max_ks, stat)
        if triggered:
            covariate_drift = True

        feature_stats[col] = {
            "ks_statistic": round(stat, 4),
            "p_value": round(pval, 6),
            "ks_threshold": settings.ks_stat_threshold,
            "p_threshold": settings.ks_pvalue_threshold,
            "triggered": triggered,
        }

    # Concept / Prediction Bias Drift on matured outcomes
    concept_drift = False
    brier_val: Optional[float] = None
    bias_val: Optional[float] = None
    n_matured = len(matured_outcomes) if matured_outcomes else 0

    if matured_outcomes and n_matured >= window:
        recent_matured = matured_outcomes[-window:]
        probs = np.asarray([float(m["probability_up"]) for m in recent_matured], dtype=float)
        actuals = np.asarray([int(m["actual_up"]) for m in recent_matured], dtype=float)
        brier_val = float(np.mean((probs - actuals) ** 2))
        bias_val = float(abs(np.mean(probs) - np.mean(actuals)))
        if brier_val > settings.brier_drift_threshold or bias_val > settings.bias_drift_threshold:
            concept_drift = True

    drift_detected = bool(covariate_drift or concept_drift)
    return {
        "drift_detected": drift_detected,
        "covariate_drift": covariate_drift,
        "concept_drift": concept_drift,
        "max_ks_statistic": round(max_ks, 4),
        "ks_threshold": settings.ks_stat_threshold,
        "window": window,
        "feature_stats": feature_stats,
        "matured_count": n_matured,
        "rolling_brier": round(brier_val, 4) if brier_val is not None else None,
        "brier_threshold": settings.brier_drift_threshold,
        "calibration_bias": round(bias_val, 4) if bias_val is not None else None,
        "bias_threshold": settings.bias_drift_threshold,
    }