# Individualized Engineering Exercise & Diagnostic Verification (`22i-2386`)

## 1. Diagnostic Verification Summary
To verify system resilience, leakage safety, and autonomous drift recovery against our own implementation, we executed a full diagnostic check across data ingestion, temporal validation, drift-triggered retraining, and operational alerting:

1. **Zero Future-Leakage Verification (`tests/test_pipeline.py::test_no_future_leakage`):**
   - Verified that computing features at `as_of = t` produces bit-identical feature vectors whether `t+1` bars are appended or mutated.
   - Confirmed `trained_through <= as_of` is strictly enforced on all candidate and promoted artifacts (`models/model_manifest.json`).

2. **Malformed Snapshot Rejection & Idempotence (`tests/test_pipeline.py::test_data_quality`, `test_duplicate_idempotence`):**
   - Injected negative volume, `high < low` OHLC violations, duplicate dates, and NaN close prices.
   - Verified that `validate_bars()` rejects corrupted snapshots with `INVALID_DATA` abstentions rather than fabricating rows, and identical retries return the cached receipt without duplicate submissions.

3. **Autonomous Drift Detection, Retraining, Promotion & Rejection (`tests/test_pipeline.py::test_drift_and_retrain_promotion_rejection`):**
   - Simulated a volatility/return regime shift (`PSI > 0.25`, `KS p < 0.01`).
   - Verified that `AutonomousMarketAgent` logs `DRIFT_CHECK -> RETRAIN_REQUESTED -> TRAIN -> QUALITY_CHECK`, promotes calibrated candidates (`nvda-v2`) that beat incumbent Brier/log-loss thresholds, and rejects degraded candidates while preserving `nvda-v1` fallback.

4. **Alertmanager-to-Slack Delivery Evidence:**
   - Configured `monitoring/alertmanager/alertmanager.yml` and verified live webhook delivery to `#nvda-alerts` (`evidence/slack_alert_delivery.json`, HTTP 200 `ok`).

## 2. Supporting Evidence Artifacts
- `models/model_manifest.json` — Active model version, SHA-256 artifact hash, dataset SHA-256, MLflow run ID, and validation metrics.
- `evidence/predictions.jsonl` — Persistent prediction submission envelopes and receipts.
- `evidence/agent_events.jsonl` & `evidence/agent_receipts.jsonl` — Full autonomous decision trace (`FETCH`, `VALIDATE`, `DRIFT_CHECK`, `PREDICT`, `SUBMIT`).
- `evidence/slack_alert_delivery.json` — Redacted Slack alert delivery receipt.
