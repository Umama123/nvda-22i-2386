from __future__ import annotations

from typing import List, Tuple
import numpy as np
import pandas as pd

FEATURE_COLUMNS: List[str] = [
    "ret_1d",
    "ret_3d",
    "ret_5d",
    "ret_10d",
    "vol_5d",
    "vol_20d",
    "close_sma5_ratio",
    "close_sma20_ratio",
    "sma5_sma20_ratio",
    "hl_spread",
    "oc_body",
    "vol_zscore_20d",
]


def build_features(bars_df: pd.DataFrame) -> pd.DataFrame:
    """
    Construct strictly causal (past-only) features at each session t.
    Row t uses only bars <= t. Zero future leakage.
    """
    df = bars_df.copy().sort_values("date", ascending=True).reset_index(drop=True)
    close = df["close"].astype(float)
    open_ = df["open"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    volume = df["volume"].astype(float)

    df["ret_1d"] = close.pct_change(1)
    df["ret_3d"] = close.pct_change(3)
    df["ret_5d"] = close.pct_change(5)
    df["ret_10d"] = close.pct_change(10)

    df["vol_5d"] = df["ret_1d"].rolling(window=5, min_periods=5).std()
    df["vol_20d"] = df["ret_1d"].rolling(window=20, min_periods=20).std()

    sma_5 = close.rolling(window=5, min_periods=5).mean()
    sma_20 = close.rolling(window=20, min_periods=20).mean()

    df["close_sma5_ratio"] = (close / sma_5) - 1.0
    df["close_sma20_ratio"] = (close / sma_20) - 1.0
    df["sma5_sma20_ratio"] = (sma_5 / sma_20) - 1.0

    df["hl_spread"] = (high - low) / close
    df["oc_body"] = (close - open_) / open_

    vol_mean_20 = volume.rolling(window=20, min_periods=20).mean()
    vol_std_20 = volume.rolling(window=20, min_periods=20).std()
    df["vol_zscore_20d"] = (volume - vol_mean_20) / (vol_std_20 + 1e-8)

    return df


def build_supervised_dataset(bars_df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.Series, pd.Series]:
    """
    Build labeled training dataset (X, y, dates).
    Target y[t] = 1 iff close[t+1] > close[t], else 0.
    The final row (t = T) has unknown next-day close and is strictly dropped.
    """
    feat_df = build_features(bars_df)
    next_close = feat_df["close"].shift(-1)
    feat_df["target"] = np.where(
        next_close.isna(),
        np.nan,
        (next_close > feat_df["close"]).astype(float),
    )

    valid_df = feat_df.dropna(subset=FEATURE_COLUMNS + ["target"]).copy()
    X = valid_df[FEATURE_COLUMNS].astype(float)
    y = valid_df["target"].astype(int)
    dates = valid_df["date"].astype(str)
    return X, y, dates


def extract_latest_feature_row(bars_df: pd.DataFrame) -> Tuple[pd.DataFrame, str]:
    """Extract feature vector for the most recent completed session t = T."""
    feat_df = build_features(bars_df)
    latest = feat_df.iloc[[-1]].copy()
    if latest[FEATURE_COLUMNS].isna().any().any():
        raise ValueError("Insufficient history to compute 20-day rolling features for latest session")
    return latest[FEATURE_COLUMNS].astype(float), str(latest["date"].iloc[0])