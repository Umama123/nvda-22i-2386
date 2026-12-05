# NVDA Market Intelligence — Detailed System Architecture & Engineering Plan

**Student Roll Number:** `22i-2386`  
**Repository:** `nvda-22i-2386`  
**Target Service:** Autonomous Daily Directional Forecasting & MLOps Pipeline for NVIDIA (`NVDA`)  
**Total Lab Window:** 240 Minutes  

---

## 1. Problem Framing & Business Constraints
We are building an unattended, auditable, subscription-grade market intelligence microservice that predicts whether `NVDA` will close higher on the next US exchange trading session (`y_t = 1` iff `close[t+1] > close[t]`, else `0`), outputting calibrated `probability_up` in `[0.0, 1.0]`.

### Key Operational Constraints
1. **Zero Future Leakage:** At session `t`, only bars `<= t` are observable. The final visible row (`t = T`) has no known next-day close and is strictly excluded from training/validation splits.
2. **Dual Execution Modes:**
   - `offline`: Operates strictly on local `/data/nvda.csv` with zero external network calls.
   - `replay`: Automatically launches an authenticated HTTP polling listener (`GET /v1/session`, `GET /v1/bars`) upon container startup without manual triggers.
3. **Resilience to Malformed Data & Regime Shifts:** The replay feed may inject invalid OHLCV bars (nulls, duplicate dates, negative volume, `high < close`) or statistical shifts (return/volatility/volume regime drift). The system must distinguish structural corruption (`INVALID_DATA` abstention) from statistical drift (automated retraining + gated promotion).
4. **Idempotence & Crash Recovery:** At most one accepted prediction per `(session_id, roll_no, event_id)` persisted locally (`predictions.jsonl`, `state.db/json`) before submission so container restarts never duplicate or alter accepted decisions.

---

## 2. End-to-End System Architecture

```text
+-----------------------------------------------------------------------------------+
|                        Instructor Central API (Replay Mode Only)                  |
|   GET /v1/session  |  GET /v1/bars  |  POST /v1/predictions  |  POST /v1/agent-events
+---------+-------------------+--------------------+--------------------+-----------+
          |                   |                    ^                    ^
          v                   v                    |                    |
+-----------------------------------------------------------------------------------+
|                     nvda-api Container (FastAPI + Autonomous Agent)               |
|                                                                                   |
|  [Listener Loop] ---> [Data Validator] ---> [Drift & Bias Detector]               |
|                              |                       |                            |
|                     (Invalid)|              (Drift)  v                            |
|                              |        [Background Retrain Worker]                 |
|                              |           |-- Train Candidate (MLflow)             |
|                              |           |-- Chronological Holdout Gate           |
|                              |           +-- Promote / Reject / Rollback          |
|                              v                       |                            |
|                     [Feature Builder] <--- [Active Model Artifact + SHA-256]      |
|                              |                                                    |
|                     [Inference / Abstain] ---> [Idempotent Receipt Store]         |
|                              |                                                    |
|                     [Prometheus /metrics]    [JSONL Evidence & Snapshots]         |
+------------------------------+------------------------------------+---------------+
                               |                                    |
                               v                                    v
                  +-------------------------+          +-------------------------+
                  |  Prometheus + Grafana   |          |   Persistent Volumes    |
                  |  Alertmanager -> Slack  |          | /data /models /evidence |
                  +-------------------------+          +-------------------------+



                  Bilkul! Pehle Slack wali baat clear kar doon aur phir tumhe ek **comprehensive, detailed, production-grade `PLAN.md**` deta hoon jo rubric ke har ek criterion ko hit karega.

### 1. Sir ko Slack par kab aur kaise add karna hai?

* **Kab:** **Phase 5** mein (jab hum `compose.yaml`, Prometheus, aur Alertmanager set up kar rahe honge—taqreeban 1.5 se 2 ghante baad).
* **Kaise:**
1. Tum apni apni Slack workspace (ya jo instructor-approved Slack workspace hai) mein ek channel banaogi, maslan `#nvda-alerts-22i-2386`.
2. Us channel mein **Incoming Webhook** enable karke `SLACK_WEBHOOK_URL` generate karogi (isay `.env` mein dalogi—Git mein kabhi commit nahi karna).
3. Sir (instructor) ko us Slack workspace/channel mein invite kar dogi (ya jo instructor ka approved channel hai uska webhook use karogi), aur Alertmanager se ek real alert (`NVDA_DriftDetected` / `NVDA_DataValidationFailed`) fire karke Slack message delivery ka **redacted screenshot** `evidence/` mein save karogi.



---

### 2. Detailed `PLAN.md` (Isay copy karke apne `PLAN.md` mein paste karo)

Yeh plan sirf bullet points nahi hai—is mein **Architecture, Data Contract, Leakage Prevention, Drift & Retraining State Machine, Observability/Slack Alerting, CI/CD, Risk Register, aur 240-Minute Timeline** sab detail se likha hai (taake **Planning & Engineering Process** ke poore 10/10 marks pakke hon):

```markdown
# NVDA Market Intelligence — Detailed System Architecture & Engineering Plan

**Student Roll Number:** `22i-2386`  
**Repository:** `nvda-22i-2386`  
**Target Service:** Autonomous Daily Directional Forecasting & MLOps Pipeline for NVIDIA (`NVDA`)  
**Total Lab Window:** 240 Minutes  

---

## 1. Problem Framing & Business Constraints
We are building an unattended, auditable, subscription-grade market intelligence microservice that predicts whether `NVDA` will close higher on the next US exchange trading session (`y_t = 1` iff `close[t+1] > close[t]`, else `0`), outputting calibrated `probability_up` in `[0.0, 1.0]`.

### Key Operational Constraints
1. **Zero Future Leakage:** At session `t`, only bars `<= t` are observable. The final visible row (`t = T`) has no known next-day close and is strictly excluded from training/validation splits.
2. **Dual Execution Modes:**
   - `offline`: Operates strictly on local `/data/nvda.csv` with zero external network calls.
   - `replay`: Automatically launches an authenticated HTTP polling listener (`GET /v1/session`, `GET /v1/bars`) upon container startup without manual triggers.
3. **Resilience to Malformed Data & Regime Shifts:** The replay feed may inject invalid OHLCV bars (nulls, duplicate dates, negative volume, `high < close`) or statistical shifts (return/volatility/volume regime drift). The system must distinguish structural corruption (`INVALID_DATA` abstention) from statistical drift (automated retraining + gated promotion).
4. **Idempotence & Crash Recovery:** At most one accepted prediction per `(session_id, roll_no, event_id)` persisted locally (`predictions.jsonl`, `state.db/json`) before submission so container restarts never duplicate or alter accepted decisions.

---

## 2. End-to-End System Architecture

```text
+-----------------------------------------------------------------------------------+
|                        Instructor Central API (Replay Mode Only)                  |
|   GET /v1/session  |  GET /v1/bars  |  POST /v1/predictions  |  POST /v1/agent-events
+---------+-------------------+--------------------+--------------------+-----------+
          |                   |                    ^                    ^
          v                   v                    |                    |
+-----------------------------------------------------------------------------------+
|                     nvda-api Container (FastAPI + Autonomous Agent)               |
|                                                                                   |
|  [Listener Loop] ---> [Data Validator] ---> [Drift & Bias Detector]               |
|                              |                       |                            |
|                     (Invalid)|              (Drift)  v                            |
|                              |        [Background Retrain Worker]                 |
|                              |           |-- Train Candidate (MLflow)             |
|                              |           |-- Chronological Holdout Gate           |
|                              |           +-- Promote / Reject / Rollback          |
|                              v                       |                            |
|                     [Feature Builder] <--- [Active Model Artifact + SHA-256]      |
|                              |                                                    |
|                     [Inference / Abstain] ---> [Idempotent Receipt Store]         |
|                              |                                                    |
|                     [Prometheus /metrics]    [JSONL Evidence & Snapshots]         |
+------------------------------+------------------------------------+---------------+
                               |                                    |
                               v                                    v
                  +-------------------------+          +-------------------------+
                  |  Prometheus + Grafana   |          |   Persistent Volumes    |
                  |  Alertmanager -> Slack  |          | /data /models /evidence |
                  +-------------------------+          +-------------------------+

```

---

## 3. Detailed Component Design

### 3.1 Data Ingestion, Validation & DVC Versioning (`src/data/`)

* **Ingestion (`ingest.py`):** Filters `Name == "NVDA"` from raw stock archive (`all_stocks_5yr.csv`), normalizes schema to `date,open,high,low,close,volume`, enforces ISO `YYYY-MM-DD` dates, casts `volume` to integer, and sorts ascending.
* **Validation Engine (`validate.py`):**
* Checks required columns, non-null/finite numeric values, unique strictly increasing dates, `open > 0`, `low > 0`, `close > 0`, `high >= max(open, close)`, `low <= min(open, close)`, and integer `volume >= 0`.
* Separates **Data Corruption** (triggers `ABSTAINED` with `reason_code="INVALID_DATA"`) from **Statistical Drift**.
* Preserves raw received snapshots verbatim under `/evidence/snapshots/` even if a subsequent API snapshot repairs an earlier bar.


* **DVC Versioning:**
* Snapshot `v1`: Initial clean NVDA training dataset tracked via `data/nvda.csv.dvc` with recorded SHA-256 hash.
* Snapshot `v2`: Updated dataset snapshot (simulating newly arrived historical bars) tracked in DVC with distinct hash and reproducible checkout verification.



### 3.2 Feature Engineering & ML Lifecycle (`src/ml/`)

* **Leakage-Safe Past-Only Features (`features.py`):**
* Multi-horizon returns: `ret_1d`, `ret_3d`, `ret_5d`, `ret_10d`.
* Volatility regimes: `vol_5d`, `vol_20d` (rolling std of `ret_1d`).
* Trend / Momentum ratios: `close_sma5_ratio`, `close_sma20_ratio`, `sma5_sma20_ratio`.
* Intraday structure: `hl_spread = (high - low) / close`, `oc_body = (close - open) / open`.
* Volume anomaly: `vol_zscore_20d = (volume - mean_20d) / (std_20d + 1e-8)`.
* Warm-up rows (first 20 trading days) and the final unlabeled row (`t = T`) are dropped cleanly before fitting.


* **Model Training & MLflow Tracking (`train.py`):**
* **Baseline Model:** Regularized `LogisticRegression` with `StandardScaler`.
* **Primary Model:** `HistGradientBoostingClassifier` wrapped in `CalibratedClassifierCV` (`method="sigmoid"`, `TimeSeriesSplit(n_splits=4)`).
* **Experiment Tracking:** Logs hyperparameters, dataset SHA-256, `trained_through` date, out-of-sample Brier score, ROC-AUC, accuracy, and balanced accuracy to MLflow, plus exports serialized model bundle + `manifest.json` (with exact file SHA-256).



### 3.3 Drift Detection, Automated Retraining & Promotion Gate (`src/ml/drift.py`)

* **Dual Drift Detection:**
1. **Covariate / Feature Drift:** Two-sample Kolmogorov-Smirnov (KS) test comparing the latest 20 valid sessions against the training reference window across `ret_1d`, `vol_20d`, and `vol_zscore_20d`. Triggered when `KS > 0.35` and `p < 0.01`.
2. **Concept / Calibration Bias Drift:** Computed over matured delayed labels (when `>= 20` matured predictions exist). Triggered if rolling Brier score `> 0.28` or mean calibration bias `|mean(p_hat) - mean(y_true)| > 0.15`.


* **Automated Retraining & Quality Gate:**
* Triggered asynchronously when actionable drift is detected (without blocking live event polling).
* **Minimum Sample Guard:** Requires `>= 120` valid labeled historical rows; otherwise logs `RETRAIN_REQUESTED` with outcome `BLOCKED` and retries automatically once enough valid bars accumulate.
* **Promotion Gate:** Evaluates candidate vs. current incumbent model on the most recent 25% chronological holdout window (`>= 30` transitions). Candidate is promoted **only if** `candidate_brier <= incumbent_brier` and all output probabilities are finite in `[0.0, 1.0]`. Passing candidates hot-swap the active model and bump `model_version`; failing candidates are logged as `REJECT` while the incumbent remains active.



### 3.4 Autonomous Agent & REST API (`src/agent/`, `src/api/`)

* **Mandatory Student Endpoints (Port `8000`):**
* `GET /health` -> `200 {"status": "ok", "roll_no": "22i-2386"}`
* `GET /ready` -> `200 {"ready": true, "model_version": "..."}` (or `503` if model unavailable)
* `GET /prediction/latest` -> Last attempted prediction envelope (`404` prior to first event)
* `GET /metrics` -> Prometheus metrics (`nvda_predictions_total`, `nvda_data_validation_failures_total`, `nvda_drift_detected`, `nvda_model_retrains_total`, `nvda_prediction_latency_seconds`, `nvda_submission_failures_total`, plus active model info & rolling Brier gauges)
* `GET /agent/status` -> Current state machine status (`roll_no`, `last_event_id`, `state`, `last_action`, `model_version`, `drift_detected`, `last_receipt_id`)


* **Agent State Machine & Tool Calls:**
* States: `IDLE -> POLLING -> FETCHING -> VALIDATING -> DRIFT_CHECKING -> PREDICTING -> SUBMITTING -> RETRAINING -> EVIDENCE_SYNC -> FINISHED`.
* Tools: `fetch_bars`, `validate_bars`, `compute_drift`, `predict_or_abstain`, `submit_prediction`, `run_retrain_pipeline`, `publish_agent_event`.
* Evidence Logs: `predictions.jsonl`, `agent_events.jsonl`, `agent_receipts.jsonl`, and `model_manifest.json` persisted on `/evidence`.



### 3.5 Infrastructure, Observability & Alerting (`compose.yaml`, `monitoring/`)

* **Docker Compose Services:**
* `nvda-api` (port `8000`): Main FastAPI + autonomous agent service.
* `mlflow` (port `5000`): Tracking server backed by persistent volume.
* `prometheus` (port `9090`): Scrapes `nvda-api:8000/metrics` every 5s and evaluates alert rules.
* `alertmanager` (port `9093`): Routes `NVDA_DriftDetected` and `NVDA_DataValidationFailed` alerts to Slack via `SLACK_WEBHOOK_URL`.
* `grafana` (port `3000`): Auto-provisioned Prometheus datasource and 6-panel operational dashboard (Predictions Rate, Validation Failures, Drift Gauge, Retrain Outcomes, Latency p50/p95, Submission Failures).


* **Slack Integration Timing:** Configured in Phase 5 (`monitoring/alertmanager/alertmanager.yml`); instructor added to the alert Slack channel and live alert delivery verified + captured as redacted evidence.

### 3.6 Testing & CI/CD (`tests/`, `.github/workflows/ci.yml`)

* **Pytest Suite:**
1. `test_data_quality`: Validates OHLCV invariants and rejects negative volume, null close, and duplicate dates.
2. `test_no_future_leakage`: Verifies features at `t` are invariant to mutations at `t+1` and final row has no label.
3. `test_prediction_contract`: Validates schema fields, SHA-256 formats, probability bounds, and abstention envelopes.
4. `test_idempotent_duplicates`: Ensures repeated polls/submissions for the same `event_id` reuse the persisted payload and receipt.
5. `test_retrain_promotion_and_rejection`: Demonstrates both successful candidate promotion and bad-candidate rejection with incumbent fallback.


* **GitHub Actions:** Runs `pytest` on every push/PR and builds + pushes versioned container images to GHCR (`ghcr.io/<owner>/nvda-22i-2386`) on `main` using `GITHUB_TOKEN`.

---

## 4. Risk Register & Mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Malformed bars corrupt feature rolling windows | False predictions or crashes | Strict validation gate prior to feature generation; emit `ABSTAINED (INVALID_DATA)` and retain last valid bars |
| Retraining triggered with too few clean rows | Overfit or failing model | Enforce minimum `120` valid labeled rows (`BLOCKED` state until satisfied) + chronological holdout gate |
| Network timeout / 429 / 503 during replay submission | Missed event deadline | Persist payload before POST; exponential backoff honoring `Retry-After` within `deadline_utc` |
| Container restart mid-session | Duplicate conflicting submission (409) | Durable receipt/payload store keyed by `(session_id, event_id)` reloaded on boot |
| Secret leakage in Git or logs | Security deduction | `.env` gitignored, token redaction in HTTP client/logs, `GITHUB_TOKEN` used in CI |

---

