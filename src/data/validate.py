from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime
from typing import Any, Dict, List, Tuple

REQUIRED_COLUMNS = ["date", "open", "high", "low", "close", "volume"]


def canonical_bars_sha256(bars: List[Dict[str, Any]]) -> str | None:
    """Compute canonical SHA-256 hex digest per shared integration contract."""
    try:
        sorted_bars = sorted(
            bars,
            key=lambda b: str(b.get("date", "")) if isinstance(b, dict) else "",
        )
        canonical = json.dumps(
            sorted_bars,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        return None


def validate_bars(bars: List[Dict[str, Any]]) -> Tuple[bool, List[str], List[Dict[str, Any]]]:
    """
    Validate OHLCV bar invariants strictly.
    Returns (is_valid, error_reasons, normalized_bars_if_valid).
    """
    errors: List[str] = []
    if not isinstance(bars, list) or len(bars) == 0:
        return False, ["Empty or non-list bars payload"], []

    seen_dates = set()
    prev_date: str | None = None
    normalized: List[Dict[str, Any]] = []

    for idx, bar in enumerate(bars):
        if not isinstance(bar, dict):
            errors.append(f"Row {idx}: bar is not an object")
            continue

        missing = [c for c in REQUIRED_COLUMNS if c not in bar or bar[c] is None]
        if missing:
            errors.append(f"Row {idx}: missing or null columns {missing}")
            continue

        date_str = str(bar["date"]).strip()
        try:
            datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError:
            errors.append(f"Row {idx}: invalid ISO date '{date_str}'")
            continue

        if date_str in seen_dates:
            errors.append(f"Row {idx}: duplicate date '{date_str}'")
            continue
        seen_dates.add(date_str)

        if prev_date is not None and date_str <= prev_date:
            errors.append(f"Row {idx}: non-chronological date '{date_str}' after '{prev_date}'")
            continue
        prev_date = date_str

        try:
            o = float(bar["open"])
            h = float(bar["high"])
            l = float(bar["low"])
            c = float(bar["close"])
            v_raw = bar["volume"]
            if isinstance(v_raw, bool):
                raise ValueError("boolean volume")
            v_float = float(v_raw)
            if not v_float.is_integer():
                errors.append(f"Row {idx} ({date_str}): fractional volume {v_raw}")
                continue
            v = int(v_float)
        except (TypeError, ValueError):
            errors.append(f"Row {idx} ({date_str}): non-numeric OHLCV values")
            continue

        if not all(math.isfinite(x) for x in (o, h, l, c)):
            errors.append(f"Row {idx} ({date_str}): non-finite price")
            continue

        if o <= 0 or h <= 0 or l <= 0 or c <= 0:
            errors.append(f"Row {idx} ({date_str}): non-positive price")
            continue

        if v < 0:
            errors.append(f"Row {idx} ({date_str}): negative volume {v}")
            continue

        if h < max(o, c) or h < l:
            errors.append(f"Row {idx} ({date_str}): high {h} < max(open={o}, close={c}, low={l})")
            continue

        if l > min(o, c) or l > h:
            errors.append(f"Row {idx} ({date_str}): low {l} > min(open={o}, close={c}, high={h})")
            continue

        normalized.append(
            {
                "date": date_str,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
            }
        )

    return len(errors) == 0, errors, normalized if len(errors) == 0 else []