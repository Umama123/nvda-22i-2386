from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
import httpx


class CentralMarketClient:
    """
    HTTP client for the instructor central API (used strictly in replay mode).
    Never logs or leaks bearer tokens.
    """

    def __init__(self, base_url: str, token: str, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def get_session(self) -> Tuple[int, Optional[Dict[str, Any]], Optional[str]]:
        url = f"{self.base_url}/v1/session"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, headers=self._headers())
            if resp.status_code == 200:
                return 200, resp.json(), None
            return resp.status_code, None, f"HTTP {resp.status_code}: {resp.text[:200]}"
        except Exception as exc:
            return 0, None, f"Transport error: {type(exc).__name__}"

    def get_bars(self, limit: int = 750) -> Tuple[int, Optional[Dict[str, Any]], Optional[str]]:
        url = f"{self.base_url}/v1/bars"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(url, params={"limit": limit}, headers=self._headers())
            if resp.status_code == 200:
                return 200, resp.json(), None
            return resp.status_code, None, f"HTTP {resp.status_code}: {resp.text[:200]}"
        except Exception as exc:
            return 0, None, f"Transport error: {type(exc).__name__}"

    def post_with_retry(
        self,
        path: str,
        payload: Dict[str, Any],
        deadline_utc: Optional[str] = None,
        max_attempts: int = 4,
    ) -> Tuple[Optional[int], Optional[Dict[str, Any]], Optional[str], int]:
        """
        Idempotent POST with exponential backoff honoring Retry-After and deadline_utc.
        Returns (http_status, receipt_json, error_str, attempts_used).
        """
        url = f"{self.base_url}{path}"
        backoff = 1.0
        attempts = 0

        deadline_dt: Optional[datetime] = None
        if deadline_utc:
            try:
                deadline_dt = datetime.fromisoformat(deadline_utc.replace("Z", "+00:00"))
            except ValueError:
                deadline_dt = None

        while attempts < max_attempts:
            if deadline_dt and datetime.now(timezone.utc) >= deadline_dt:
                return None, None, "Deadline exceeded before request attempt", attempts

            attempts += 1
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(url, json=payload, headers=self._headers())
                code = resp.status_code
                if code in (200, 201):
                    return code, resp.json(), None, attempts
                if code in (401, 403, 409, 413, 422):
                    return code, None, f"Non-retryable HTTP {code}: {resp.text[:200]}", attempts

                # Transient 429 / 503 / 5xx
                retry_after = resp.headers.get("Retry-After")
                sleep_s = float(retry_after) if (retry_after and retry_after.isdigit()) else backoff
                backoff = min(backoff * 2.0, 8.0)
                if attempts < max_attempts:
                    time.sleep(sleep_s)
                else:
                    return code, None, f"Transient HTTP {code} exhausted retries", attempts
            except Exception as exc:
                if attempts >= max_attempts:
                    return None, None, f"Transport error after {attempts} attempts: {type(exc).__name__}", attempts
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 8.0)

        return None, None, "Max retry attempts reached", attempts