from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    roll_no: str = "22i-2386"
    data_mode: str = "offline"  # offline | replay
    dataset_path: str = "/data/nvda.csv"
    market_api_url: str = ""
    market_api_token: str = ""
    session_id: str = ""
    poll_seconds: int = 5
    bars_limit: int = 750
    evidence_path: str = "/evidence"
    model_dir: str = "/models"
    mlflow_tracking_uri: str = "http://mlflow:5000"
    slack_webhook_url: str = ""

    # Frozen operational & ML policy thresholds (per DECISIONS.md)
    min_train_rows: int = 120
    min_holdout_rows: int = 30
    drift_window: int = 20
    ks_stat_threshold: float = 0.35
    ks_pvalue_threshold: float = 0.01
    brier_drift_threshold: float = 0.28
    bias_drift_threshold: float = 0.15


def get_settings() -> Settings:
    return Settings()


def resolve_local_path(configured_path: str, local_fallback: str) -> Path:
    p = Path(configured_path)
    if p.exists() or (str(p).startswith(("/data", "/models", "/evidence")) and Path("/.dockerenv").exists()):
        return p
    return Path(local_fallback)