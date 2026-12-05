from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import pandas as pd

from src.data.validate import validate_bars


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ingest_nvda(raw_csv: Path, out_csv: Path, trim_tail: int = 0) -> dict:
    df = pd.read_csv(raw_csv)
    df.columns = [c.strip().lower() for c in df.columns]

    if "name" in df.columns:
        df = df[df["name"].astype(str).str.upper() == "NVDA"].copy()
    elif "symbol" in df.columns:
        df = df[df["symbol"].astype(str).str.upper() == "NVDA"].copy()

    required = ["date", "open", "high", "low", "close", "volume"]
    df = df[required].copy()
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df = df.sort_values("date", ascending=True).drop_duplicates(subset=["date"], keep="last")

    if trim_tail > 0:
        df = df.iloc[:-trim_tail].copy()

    df["volume"] = df["volume"].round().astype("int64")
    records = df.to_dict(orient="records")
    is_valid, errors, clean_records = validate_bars(records)
    if not is_valid:
        raise ValueError(f"Ingested NVDA dataset failed validation: {errors[:5]}")

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    clean_df = pd.DataFrame(clean_records)
    clean_df.to_csv(out_csv, index=False)

    return {
        "output_path": str(out_csv),
        "rows": len(clean_df),
        "start_date": clean_df["date"].iloc[0],
        "end_date": clean_df["date"].iloc[-1],
        "sha256": file_sha256(out_csv),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest and normalize NVDA OHLCV dataset")
    parser.add_argument("--raw", type=Path, default=Path("raw_data/all_stocks_5yr.csv"))
    parser.add_argument("--out", type=Path, default=Path("data/nvda.csv"))
    parser.add_argument("--trim-tail", type=int, default=0, help="Trim N rows from tail to simulate v1 snapshot")
    args = parser.parse_args()
    meta = ingest_nvda(args.raw, args.out, args.trim_tail)
    print(meta)