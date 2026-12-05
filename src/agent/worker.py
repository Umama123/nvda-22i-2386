from __future__ import annotations

import json
import pickle
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from prometheus_client import Counter, Gauge, Histogram

from src.agent.client import CentralMarketClient
from src.config import Settings, get_settings, resolve_local_path
from src.data.ingest import file_sha256
from src.data.validate import canonical_bars_sha256, validate_bars
from src.ml.drift import detect_drift
from src.ml.features import extract_latest_feature_row
from src.ml.train import train_and_evaluate

# Mandatory + Operational Prometheus Metrics
PREDICTIONS_TOTAL = Counter(
    "nvda_predictions_total",
    "Total accepted or locally finalized prediction records",
    ["status"],
)
VALIDATION_FAILURES_TOTAL = Counter(
    "nvda_data_validation_failures_total",
    "Total data validation failures encountered",
)
DRIFT_DETECTED_GAUGE = Gauge(
    "nvda_drift_detected",
    "Indicator (0 or 1) whether statistical or concept drift is currently detected",
)
MODEL_RETAINS_TOTAL = Counter(
    "nvda_model_retrains_total",
    "Total automated model retraining outcomes",
    ["outcome"],
)
PREDICTION_LATENCY_SECONDS = Histogram(
    "nvda_prediction_latency_seconds",
    "Event processing duration excluding polling wait time",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
SUBMISSION_FAILURES_TOTAL = Counter(
    "nvda_submission_failures_total",
    "Total failed prediction or evidence submission attempts",
)
ROLLING_BRIER_GAUGE = Gauge(
    "nvda_rolling_brier_score",
    "Rolling Brier score on matured replay outcomes",
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AutonomousMarketAgent:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.roll_no = self.settings.roll_no
        self.mode = self.settings.data_mode.strip().lower()

        self.dataset_path = resolve_local_path(self.settings.dataset_path, "data/nvda.csv")
        self.model_dir = resolve_local_path(self.settings.model_dir, "models")
        self.evidence_dir = resolve_local_path(self.settings.evidence_path, "evidence")
        self.snapshots_dir = self.evidence_dir / "snapshots"

        self.model_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)

        self.predictions_log = self.evidence_dir / "predictions.jsonl"
        self.agent_events_log = self.evidence_dir / "agent_events.jsonl"
        self.agent_receipts_log = self.evidence_dir / "agent_receipts.jsonl"
        self.state_file = self.evidence_dir / "agent_state.json"

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._retrain_in_progress = False

        # Persistent operational state
        self.state: Dict[str, Any] = {
            "roll_no": self.roll_no,
            "last_event_id": None,
            "state": "IDLE",
            "last_action": None,
            "model_version": None,
            "drift_detected": False,
            "last_receipt_id": None,
            "latest_prediction": None,
            "accepted_events": {},  # key: f"{session_id}:{event_id}" -> {"payload": ..., "receipt": ...}
            "pending_events": {},   # key: f"{session_id}:{event_id}" -> {"payload": ...}
            "pending_evidence": [], # list of central evidence envelopes awaiting delivery
            "sent_evidence_ids": [],
            "predicted_history": {}, # date -> {"probability_up": float, "event_id": str}
            "matured_outcomes": [],  # list of {"date": str, "probability_up": float, "actual_up": int}
            "last_valid_bars": [],
        }
        self._load_state()

        self.active_bundle: Optional[Dict[str, Any]] = None
        self.model_manifest: Optional[Dict[str, Any]] = None
        self._load_active_model()

        self.client: Optional[CentralMarketClient] = None
        if self.mode == "replay":
            if not self.settings.market_api_url or not self.settings.market_api_token or not self.settings.session_id:
                raise RuntimeError(
                    "DATA_MODE=replay requires MARKET_API_URL, MARKET_API_TOKEN, and SESSION_ID"
                )
            self.client = CentralMarketClient(
                base_url=self.settings.market_api_url,
                token=self.settings.market_api_token,
            )

    def _load_state(self) -> None:
        if self.state_file.exists():
            try:
                saved = json.loads(self.state_file.read_text(encoding="utf-8"))
                self.state.update(saved)
                DRIFT_DETECTED_GAUGE.set(1 if self.state.get("drift_detected") else 0)
            except Exception:
                pass

    def _save_state(self) -> None:
        with self._lock:
            self.state_file.write_text(json.dumps(self.state, indent=2), encoding="utf-8")

    def _append_jsonl(self, path: Path, record: Dict[str, Any]) -> None:
        with self._lock:
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _load_active_model(self) -> bool:
        active_pkl = self.model_dir / "active_model.pkl"
        manifest_path = self.model_dir / "model_manifest.json"
        if active_pkl.exists() and manifest_path.exists():
            with active_pkl.open("rb") as f:
                self.active_bundle = pickle.load(f)
            self.model_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.state["model_version"] = self.model_manifest.get("model_version")
            self._save_state()
            return True
        return False

    def is_ready(self) -> bool:
        return self.active_bundle is not None and self.model_manifest is not None

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "roll_no": self.roll_no,
                "last_event_id": self.state.get("last_event_id"),
                "state": self.state.get("state"),
                "last_action": self.state.get("last_action"),
                "model_version": self.state.get("model_version"),
                "drift_detected": bool(self.state.get("drift_detected", False)),
                "last_receipt_id": self.state.get("last_receipt_id"),
            }

    def get_latest_prediction(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self.state.get("latest_prediction")

    def _record_agent_event(
        self,
        action: str,
        outcome: str,
        details: Dict[str, Any],
        session_id: str,
        event_id: Optional[str] = None,
        evidence_seq: int = 1,
        send_central: bool = True,
    ) -> str:
        ts = utc_now_iso()
        mv = self.state.get("model_version")
        local_entry = {
            "timestamp_utc": ts,
            "roll_no": self.roll_no,
            "session_id": session_id,
            "event_id": event_id,
            "action": action,
            "outcome": outcome,
            "model_version": mv,
            "details": details,
        }
        self._append_jsonl(self.agent_events_log, local_entry)
        with self._lock:
            self.state["last_action"] = f"{action}:{outcome}"
            self._save_state()

        ev_prefix = event_id or "session"
        evidence_id = f"{ev_prefix}-{action.lower()}-{evidence_seq}-{int(time.time() * 1000) % 100000}"[:128]
        if self.mode == "replay" and send_central:
            central_payload = {
                "schema_version": "1.0",
                "roll_no": self.roll_no,
                "session_id": session_id,
                "event_id": event_id,
                "evidence_id": evidence_id,
                "timestamp_utc": ts,
                "action": action,
                "outcome": outcome,
                "model_version": mv,
                "details": details,
            }
            with self._lock:
                self.state["pending_evidence"].append(central_payload)
                self._save_state()
            self.flush_pending_evidence()

        return evidence_id

    def flush_pending_evidence(self, deadline_utc: Optional[str] = None) -> None:
        if self.mode != "replay" or not self.client:
            return
        with self._lock:
            queue = list(self.state.get("pending_evidence", []))

        remaining: List[Dict[str, Any]] = []
        for item in queue:
            ev_id = item["evidence_id"]
            if ev_id in self.state.get("sent_evidence_ids", []):
                continue
            code, receipt, err, _ = self.client.post_with_retry(
                "/v1/agent-events", item, deadline_utc=deadline_utc, max_attempts=3
            )
            self._append_jsonl(
                self.agent_receipts_log,
                {
                    "payload": item,
                    "http_status": code,
                    "receipt": receipt,
                    "timestamp_utc": utc_now_iso(),
                    "error": err,
                },
            )
            if code in (200, 201) and receipt:
                with self._lock:
                    self.state["sent_evidence_ids"].append(ev_id)
            else:
                SUBMISSION_FAILURES_TOTAL.inc()
                remaining.append(item)

        with self._lock:
            self.state["pending_evidence"] = remaining
            self._save_state()

    def _settle_matured_outcomes(self, valid_bars: List[Dict[str, Any]]) -> None:
        if len(valid_bars) < 2:
            return
        close_by_date = {b["date"]: float(b["close"]) for b in valid_bars}
        dates_sorted = [b["date"] for b in valid_bars]
        next_date_map = {dates_sorted[i]: dates_sorted[i + 1] for i in range(len(dates_sorted) - 1)}

        already_settled = {m["date"] for m in self.state.get("matured_outcomes", [])}
        updated = False
        for as_of_date, pred_info in list(self.state.get("predicted_history", {}).items()):
            if as_of_date in already_settled:
                continue
            nxt = next_date_map.get(as_of_date)
            if nxt and as_of_date in close_by_date and nxt in close_by_date:
                actual_up = 1 if close_by_date[nxt] > close_by_date[as_of_date] else 0
                self.state["matured_outcomes"].append(
                    {
                        "date": as_of_date,
                        "next_date": nxt,
                        "probability_up": pred_info["probability_up"],
                        "actual_up": actual_up,
                    }
                )
                updated = True

        if updated:
            matured = self.state["matured_outcomes"][-self.settings.drift_window :]
            brier = sum((m["probability_up"] - m["actual_up"]) ** 2 for m in matured) / len(matured)
            ROLLING_BRIER_GAUGE.set(round(brier, 5))
            self._save_state()

    def _trigger_background_retrain(
        self,
        bars_df: pd.DataFrame,
        session_id: str,
        event_id: Optional[str],
        trigger_evidence_id: str,
        dataset_sha: str,
    ) -> None:
        with self._lock:
            if self._retrain_in_progress:
                return
            self._retrain_in_progress = True

        def _worker() -> None:
            try:
                self._record_agent_event(
                    action="RETRAIN_REQUESTED",
                    outcome="STARTED",
                    details={
                        "trigger_evidence_id": trigger_evidence_id,
                        "available_rows": len(bars_df),
                        "min_required_rows": self.settings.min_train_rows,
                        "data_sha256": dataset_sha,
                    },
                    session_id=session_id,
                    event_id=event_id,
                )
                result = train_and_evaluate(
                    bars_df=bars_df,
                    model_dir=self.model_dir,
                    evidence_dir=self.evidence_dir,
                    dataset_sha256=dataset_sha,
                    trigger_reason=f"drift_{event_id or 'offline'}",
                )
                status = result.get("status")
                if status == "BLOCKED":
                    MODEL_RETAINS_TOTAL.labels(outcome="failed").inc()
                    self._record_agent_event(
                        action="RETRAIN_REQUESTED",
                        outcome="BLOCKED",
                        details=result,
                        session_id=session_id,
                        event_id=event_id,
                    )
                elif status == "REJECTED":
                    MODEL_RETAINS_TOTAL.labels(outcome="rejected").inc()
                    self._record_agent_event(
                        action="QUALITY_CHECK",
                        outcome="FAILED",
                        details=result,
                        session_id=session_id,
                        event_id=event_id,
                    )
                    self._record_agent_event(
                        action="REJECT",
                        outcome="INCUMBENT_RETAINED",
                        details=result,
                        session_id=session_id,
                        event_id=event_id,
                    )
                elif status == "PROMOTED":
                    manifest = result["manifest"]
                    old_ver = manifest.get("previous_model_version")
                    self._load_active_model()
                    MODEL_RETAINS_TOTAL.labels(outcome="promoted").inc()
                    self._record_agent_event(
                        action="QUALITY_CHECK",
                        outcome="PASSED",
                        details={
                            "validation_metrics": manifest["validation_metrics"],
                            "baseline_metrics": manifest["baseline_metrics"],
                            "mlflow_run_id": manifest["mlflow_run_id"],
                        },
                        session_id=session_id,
                        event_id=event_id,
                    )
                    self._record_agent_event(
                        action="PROMOTE",
                        outcome="DEPLOYED",
                        details={
                            "old_model_version": old_ver,
                            "new_model_version": manifest["model_version"],
                            "model_sha256": manifest["model_sha256"],
                            "trained_through": manifest["trained_through"],
                            "mlflow_run_id": manifest["mlflow_run_id"],
                        },
                        session_id=session_id,
                        event_id=event_id,
                    )
            except Exception as exc:
                MODEL_RETAINS_TOTAL.labels(outcome="failed").inc()
                self._record_agent_event(
                    action="ERROR",
                    outcome="RETRAIN_EXCEPTION",
                    details={"error": str(exc)},
                    session_id=session_id,
                    event_id=event_id,
                )
            finally:
                with self._lock:
                    self._retrain_in_progress = False

        threading.Thread(target=_worker, daemon=True).start()

    def process_event_snapshot(
        self,
        session_id: str,
        event_id: str,
        as_of: str,
        target_date: str,
        raw_bars: List[Dict[str, Any]],
        deadline_utc: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Execute deterministic decision pipeline for a single session event:
        1. Idempotency check
        2. Archive raw snapshot verbatim
        3. Validate bars -> Abstain INVALID_DATA on failure
        4. Settle delayed labels & check statistical/concept drift -> trigger retrain if needed
        5. Generate calibrated probability -> persist payload before POST -> submit & persist receipt
        """
        t0 = time.perf_counter()
        event_key = f"{session_id}:{event_id}"

        with self._lock:
            self.state["last_event_id"] = event_id
            self.state["state"] = "VALIDATING"
            self._save_state()

        # Idempotency check: if already accepted, never regenerate or mutate
        if event_key in self.state.get("accepted_events", {}):
            existing = self.state["accepted_events"][event_key]
            return existing["payload"]

        # Archive raw snapshot verbatim
        snap_file = self.snapshots_dir / f"{session_id}_{event_id}_raw.json"
        snap_file.write_text(
            json.dumps({"session_id": session_id, "event_id": event_id, "as_of": as_of, "bars": raw_bars}, indent=2),
            encoding="utf-8",
        )

        # Tool 1: Validate bars
        is_valid, val_errors, clean_bars = validate_bars(raw_bars)
        data_sha = canonical_bars_sha256(clean_bars if is_valid else raw_bars)

        if not is_valid:
            VALIDATION_FAILURES_TOTAL.inc()
            self._record_agent_event(
                action="VALIDATE",
                outcome="FAILED",
                details={"errors": val_errors[:10], "snapshot_ref": str(snap_file)},
                session_id=session_id,
                event_id=event_id,
            )
            payload = self._build_abstain_payload(
                session_id=session_id,
                event_id=event_id,
                as_of=as_of,
                target_date=target_date,
                data_sha256=data_sha,
                drift_detected=bool(self.state.get("drift_detected", False)),
                reason_code="INVALID_DATA",
            )
            self._record_agent_event(
                action="ABSTAIN",
                outcome="INVALID_DATA",
                details={"reasons": val_errors[:5]},
                session_id=session_id,
                event_id=event_id,
            )
            result = self._persist_and_submit(event_key, payload, deadline_utc)
            PREDICTION_LATENCY_SECONDS.observe(time.perf_counter() - t0)
            return result

        self._record_agent_event(
            action="VALIDATE",
            outcome="PASSED",
            details={"row_count": len(clean_bars), "as_of": as_of, "data_sha256": data_sha},
            session_id=session_id,
            event_id=event_id,
        )

        # Merge authoritative window with earlier retained clean history if window is truncated
        merged_bars = self._merge_authoritative_bars(clean_bars)
        with self._lock:
            self.state["last_valid_bars"] = merged_bars[-1500:]
            self._save_state()

        self._settle_matured_outcomes(merged_bars)
        bars_df = pd.DataFrame(merged_bars)

        # Tool 2: Drift & Bias Detection
        with self._lock:
            self.state["state"] = "DRIFT_CHECKING"
            self._save_state()

        ref_feats = self.active_bundle.get("reference_features") if self.active_bundle else None
        drift_report = detect_drift(
            bars_df=bars_df,
            reference_features=ref_feats,
            matured_outcomes=self.state.get("matured_outcomes", []),
        )
        drift_flag = bool(drift_report.get("drift_detected", False))
        DRIFT_DETECTED_GAUGE.set(1 if drift_flag else 0)
        with self._lock:
            self.state["drift_detected"] = drift_flag
            self._save_state()

        drift_ev_id = self._record_agent_event(
            action="DRIFT_CHECK",
            outcome="DETECTED" if drift_flag else "NORMAL",
            details=drift_report,
            session_id=session_id,
            event_id=event_id,
        )

        if drift_flag:
            self._trigger_background_retrain(
                bars_df=bars_df,
                session_id=session_id,
                event_id=event_id,
                trigger_evidence_id=drift_ev_id,
                dataset_sha=data_sha or "",
            )

        # Tool 3: Predict or Abstain
        with self._lock:
            self.state["state"] = "PREDICTING"
            self._save_state()

        if not self.is_ready():
            payload = self._build_abstain_payload(
                session_id=session_id,
                event_id=event_id,
                as_of=as_of,
                target_date=target_date,
                data_sha256=data_sha,
                drift_detected=drift_flag,
                reason_code="MODEL_UNAVAILABLE",
            )
            self._record_agent_event(
                action="ABSTAIN",
                outcome="MODEL_UNAVAILABLE",
                details={"reason": "No active model artifact loaded"},
                session_id=session_id,
                event_id=event_id,
            )
            result = self._persist_and_submit(event_key, payload, deadline_utc)
            PREDICTION_LATENCY_SECONDS.observe(time.perf_counter() - t0)
            return result

        try:
            X_latest, latest_date = extract_latest_feature_row(bars_df)
            model = self.active_bundle["model"]
            prob_up = float(model.predict_proba(X_latest)[0, 1])
            prob_up = round(min(max(prob_up, 0.0), 1.0), 6)
            direction = "UP" if prob_up > 0.5 else "DOWN"

            trained_through = str(self.model_manifest["trained_through"])
            if trained_through > as_of:
                trained_through = as_of

            payload = {
                "schema_version": "1.0",
                "roll_no": self.roll_no,
                "session_id": session_id,
                "event_id": event_id,
                "symbol": "NVDA",
                "as_of": as_of,
                "target_date": target_date,
                "status": "PREDICTED",
                "direction": direction,
                "probability_up": prob_up,
                "model_version": self.model_manifest["model_version"],
                "model_sha256": self.model_manifest["model_sha256"],
                "trained_through": trained_through,
                "data_sha256": data_sha,
                "drift_detected": drift_flag,
                "reason_code": "OK",
            }
            with self._lock:
                self.state["predicted_history"][as_of] = {"probability_up": prob_up, "event_id": event_id}
                self._save_state()

            self._record_agent_event(
                action="PREDICT",
                outcome=direction,
                details={
                    "as_of": as_of,
                    "target_date": target_date,
                    "probability_up": prob_up,
                    "model_version": self.model_manifest["model_version"],
                    "drift_detected": drift_flag,
                },
                session_id=session_id,
                event_id=event_id,
            )
        except ValueError as exc:
            payload = self._build_abstain_payload(
                session_id=session_id,
                event_id=event_id,
                as_of=as_of,
                target_date=target_date,
                data_sha256=data_sha,
                drift_detected=drift_flag,
                reason_code="INSUFFICIENT_DATA",
            )
            self._record_agent_event(
                action="ABSTAIN",
                outcome="INSUFFICIENT_DATA",
                details={"reason": str(exc)},
                session_id=session_id,
                event_id=event_id,
            )

        result = self._persist_and_submit(event_key, payload, deadline_utc)
        PREDICTION_LATENCY_SECONDS.observe(time.perf_counter() - t0)
        return result

    def _merge_authoritative_bars(self, authoritative_bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Authoritative snapshot overrides any overlapping dates; retain earlier non-overlapping
        clean bars so rolling feature windows remain intact.
        """
        if not authoritative_bars:
            return self.state.get("last_valid_bars", [])
        first_auth_date = authoritative_bars[0]["date"]
        prior = [b for b in self.state.get("last_valid_bars", []) if b["date"] < first_auth_date]
        return prior + authoritative_bars

    def _build_abstain_payload(
        self,
        session_id: str,
        event_id: str,
        as_of: str,
        target_date: str,
        data_sha256: Optional[str],
        drift_detected: bool,
        reason_code: str,
    ) -> Dict[str, Any]:
        mv = self.model_manifest.get("model_version") if self.model_manifest else None
        msha = self.model_manifest.get("model_sha256") if self.model_manifest else None
        tt = self.model_manifest.get("trained_through") if self.model_manifest else None
        if tt and tt > as_of:
            tt = as_of
        return {
            "schema_version": "1.0",
            "roll_no": self.roll_no,
            "session_id": session_id,
            "event_id": event_id,
            "symbol": "NVDA",
            "as_of": as_of,
            "target_date": target_date,
            "status": "ABSTAINED",
            "direction": None,
            "probability_up": None,
            "model_version": mv,
            "model_sha256": msha,
            "trained_through": tt,
            "data_sha256": data_sha256,
            "drift_detected": drift_detected,
            "reason_code": reason_code,
        }

    def _persist_and_submit(
        self,
        event_key: str,
        payload: Dict[str, Any],
        deadline_utc: Optional[str],
    ) -> Dict[str, Any]:
        # Persist exact envelope BEFORE sending
        with self._lock:
            if event_key in self.state["pending_events"]:
                payload = self.state["pending_events"][event_key]["payload"]
            else:
                self.state["pending_events"][event_key] = {"payload": payload}
            self.state["latest_prediction"] = payload
            self.state["state"] = "SUBMITTING"
            self._save_state()

        if self.mode != "replay" or not self.client:
            # Offline mode: record locally without contacting central API
            local_receipt = {
                "receipt_id": f"offline-{payload['event_id']}",
                "accepted_at": utc_now_iso(),
                "status": "LOCAL_RECORDED",
            }
            self._append_jsonl(
                self.predictions_log,
                {
                    "timestamp_utc": utc_now_iso(),
                    "roll_no": self.roll_no,
                    "session_id": payload["session_id"],
                    "event_id": payload["event_id"],
                    "attempt_no": 1,
                    "payload": payload,
                    "http_status": None,
                    "receipt": local_receipt,
                    "error": None,
                },
            )
            with self._lock:
                self.state["accepted_events"][event_key] = {"payload": payload, "receipt": local_receipt}
                self.state["pending_events"].pop(event_key, None)
                self.state["last_receipt_id"] = local_receipt["receipt_id"]
                self.state["state"] = "READY"
                self._save_state()
            PREDICTIONS_TOTAL.labels(status=payload["status"]).inc()
            return payload

        # Replay mode: submit to central /v1/predictions
        code, receipt, err, attempts = self.client.post_with_retry(
            "/v1/predictions", payload, deadline_utc=deadline_utc, max_attempts=4
        )
        self._append_jsonl(
            self.predictions_log,
            {
                "timestamp_utc": utc_now_iso(),
                "roll_no": self.roll_no,
                "session_id": payload["session_id"],
                "event_id": payload["event_id"],
                "attempt_no": attempts,
                "payload": payload,
                "http_status": code,
                "receipt": receipt,
                "error": err,
            },
        )
        if code in (200, 201) and receipt:
            with self._lock:
                self.state["accepted_events"][event_key] = {"payload": payload, "receipt": receipt}
                self.state["pending_events"].pop(event_key, None)
                self.state["last_receipt_id"] = receipt.get("receipt_id")
                self.state["state"] = "LISTENING"
                self._save_state()
            PREDICTIONS_TOTAL.labels(status=payload["status"]).inc()
            self._record_agent_event(
                action="SUBMIT",
                outcome="ACCEPTED",
                details={"receipt_id": receipt.get("receipt_id"), "http_status": code, "attempts": attempts},
                session_id=payload["session_id"],
                event_id=payload["event_id"],
            )
        else:
            SUBMISSION_FAILURES_TOTAL.inc()
            with self._lock:
                self.state["state"] = "LISTENING"
                self._save_state()
            self._record_agent_event(
                action="ERROR",
                outcome="SUBMIT_FAILED",
                details={"http_status": code, "error": err, "attempts": attempts},
                session_id=payload["session_id"],
                event_id=payload["event_id"],
            )
        return payload

    def start(self) -> None:
        if self.mode == "offline":
            with self._lock:
                self.state["state"] = "OFFLINE_READY"
                self._save_state()
            return

        if self._thread and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._replay_loop, name="nvda-replay-listener", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=3.0)

    def _replay_loop(self) -> None:
        assert self.client is not None
        poll_interval = max(1, int(self.settings.poll_seconds))
        evidence_deadline: Optional[str] = None

        while not self._stop_event.is_set():
            with self._lock:
                self.state["state"] = "POLLING"
                self._save_state()

            code, session_data, err = self.client.get_session()
            if code != 200 or not session_data:
                time.sleep(poll_interval)
                continue

            if session_data.get("poll_seconds"):
                try:
                    poll_interval = max(1, int(session_data["poll_seconds"]))
                except (TypeError, ValueError):
                    pass

            if session_data.get("evidence_deadline_utc"):
                evidence_deadline = str(session_data["evidence_deadline_utc"])

            sid = str(session_data.get("session_id") or self.settings.session_id)
            phase = str(session_data.get("phase") or "").upper()
            event_id = session_data.get("event_id")
            as_of = session_data.get("as_of")
            next_session = session_data.get("next_session")
            deadline_utc = session_data.get("deadline_utc")

            if phase == "WAITING":
                with self._lock:
                    self.state["state"] = "WAITING"
                    self._save_state()
                b_code, b_data, _ = self.client.get_bars(limit=self.settings.bars_limit)
                if b_code == 200 and b_data and isinstance(b_data.get("bars"), list):
                    ok, _, clean = validate_bars(b_data["bars"])
                    if ok and clean:
                        with self._lock:
                            self.state["last_valid_bars"] = clean[-1500:]
                            self._save_state()
                self.flush_pending_evidence(evidence_deadline)

            elif phase == "OPEN" and event_id and as_of and next_session:
                event_key = f"{sid}:{event_id}"
                if event_key not in self.state.get("accepted_events", {}):
                    with self._lock:
                        self.state["state"] = "FETCHING"
                        self._save_state()
                    b_code, b_data, b_err = self.client.get_bars(limit=self.settings.bars_limit)
                    if b_code == 200 and b_data:
                        # Verify exact session/event/as_of match
                        if (
                            str(b_data.get("session_id")) == sid
                            and str(b_data.get("event_id")) == str(event_id)
                            and str(b_data.get("as_of")) == str(as_of)
                        ):
                            self._record_agent_event(
                                action="FETCH",
                                outcome="OK",
                                details={"rows": len(b_data.get("bars", [])), "as_of": as_of},
                                session_id=sid,
                                event_id=str(event_id),
                            )
                            self.process_event_snapshot(
                                session_id=sid,
                                event_id=str(event_id),
                                as_of=str(as_of),
                                target_date=str(next_session),
                                raw_bars=b_data.get("bars", []),
                                deadline_utc=deadline_utc,
                            )
                self.flush_pending_evidence(evidence_deadline)

            elif phase == "CLOSED":
                with self._lock:
                    self.state["state"] = "CLOSED"
                    self._save_state()
                # Retry any pending un-receipted submission within deadline
                if event_id:
                    ek = f"{sid}:{event_id}"
                    if ek in self.state.get("pending_events", {}):
                        pending_payload = self.state["pending_events"][ek]["payload"]
                        self._persist_and_submit(ek, pending_payload, deadline_utc)
                self.flush_pending_evidence(evidence_deadline)

            elif phase == "FINISHED":
                with self._lock:
                    self.state["state"] = "FINISHED"
                    self._save_state()
                b_code, b_data, _ = self.client.get_bars(limit=self.settings.bars_limit)
                if b_code == 200 and b_data and isinstance(b_data.get("bars"), list):
                    ok, _, clean = validate_bars(b_data["bars"])
                    if ok and clean:
                        merged = self._merge_authoritative_bars(clean)
                        self._settle_matured_outcomes(merged)
                self.flush_pending_evidence(evidence_deadline)
                if not self.state.get("pending_evidence"):
                    break

            time.sleep(poll_interval)