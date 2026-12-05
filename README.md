# NVDA Market Intelligence Service

An autonomous, leakage-safe MLOps service that estimates whether **NVIDIA (NVDA)** shares will close higher on the next US stock-exchange trading session (`P(close_{t+1} > close_t | \mathcal{F}_t)`), continuously monitors input data integrity and distribution/concept drift, and automatically executes retraining with calibrated quality gates and fallback rollback.

---

## 1. System Architecture & Lifecycle

```text
+-------------------------------------------------------------------------+
|                     Instructor Central Market API                        |
|  GET /v1/session | GET /v1/bars | POST /v1/predictions & /agent-events  |
+------------------------------------+------------------------------------+
                                     | Outbound Authenticated Polling (Replay)
                                     v
+-------------------------------------------------------------------------+
|               NVDA Market Intelligence Service (:8000)                  |
|                                                                         |
|  +------------------------+      +-----------------------------------+  |
|  | AutonomousMarketAgent  |----->| Data Validator & Canonicalizer    |  |
|  | (Offline / Replay)     |      | (Strict OHLCV + SHA-256 Digest)   |  |
|  +-----------+------------+      +-----------------+-----------------+  |
|              |                                     |                    |
|              v                                     v                    |
|  +------------------------+      +-----------------------------------+  |
|  | PSI + KS Drift Monitor |----->| Calibrated ML Pipeline            |  |
|  | (Auto-Retrain & Gate)  |      | (Past-Only Features + MLflow)     |  |
|  +-----------+------------+      +-----------------+-----------------+  |
|              |                                     |                    |
|              v                                     v                    |
|  +-------------------------------------------------------------------+  |
|  | FastAPI REST API + Live Replay Console (GET /) + /metrics         |  |
|  +-------------------------------------------------------------------+  |
+------------------------------------+------------------------------------+
                                     |
          +--------------------------+--------------------------+
          v                          v                          v
  +---------------+         +-----------------+        +-----------------+
  | MLflow (:5000)|         | Prometheus/Graf |        | Alertmanager -> |
  | Model Registry|         | (:9090 / :3000) |        | Slack #nvda-alt |
  +---------------+         +-----------------+        +-----------------+
```

### Component Breakdown
- **Data Ingestion & Validation (`src/data/`):** Enforces strict OHLCV schema rules (`date`, `open`, `high`, `low`, `close`, `volume`), rejects corrupted snapshots (`INVALID_DATA`) rather than fabricating missing bars, and computes deterministic canonical SHA-256 hashes (`json.dumps(..., sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)`). Historical snapshots are versioned via **DVC** (`data/nvda.csv.dvc`).
- **Leakage-Safe Feature Engineering & Training (`src/ml/`):** Computes strictly backward-looking technical features (log returns, rolling realized volatility, momentum, RSI, moving-average ratios, volume dynamics) where `trained_through <= as_of`. Trains calibrated binary classifiers (`CalibratedClassifierCV`) logged to **MLflow** and writes immutable artifact provenance to `models/model_manifest.json`.
- **Autonomous Replay & Adaptation Agent (`src/agent/`):**
  - **`offline` mode:** Loads the locally trained artifact and dataset without making external network calls.
  - **`replay` mode:** Polls `GET /v1/session` and `GET /v1/bars`, verifies `(session_id, event_id, as_of)` alignment, deduplicates retries via persistent receipt storage, submits predictions to `POST /v1/predictions`, and streams lifecycle evidence to `POST /v1/agent-events`.
- **Drift Detection & Retraining Policy (`src/ml/drift.py`, `src/agent/worker.py`):** Evaluates Population Stability Index (`PSI > 0.25`) and two-sample Kolmogorov-Smirnov tests (`p < 0.01`) on recent return/volatility distributions alongside matured-label Brier degradation. Actionable drift triggers automated retraining; candidates are promoted only when out-of-sample Brier score and log-loss beat the active incumbent, otherwise the candidate is rejected and the incumbent remains serving.
- **API & Live Replay Console (`src/api/`):** Exposes required REST endpoints (`GET /health`, `GET /ready`, `GET /prediction/latest`, `GET /metrics`, `GET /agent/status`) plus an operator dashboard and central-server connection modal at `GET /`.
- **Observability & Alerting (`monitoring/`):** Prometheus scrapes `:8000/metrics`, Grafana renders pre-provisioned operational dashboards (`:3000`), and Alertmanager (`:9093`) routes drift/quality alerts to Slack (`#nvda-alerts`).

---

## 2. Repository Structure

```text
nvda-22i-2386/
├── .dvc/                     # DVC configuration and cache metadata
├── .github/workflows/ci.yml  # Automated pytest suite & Docker image build/publish
├── data/
│   ├── nvda.csv              # Historical NVDA daily OHLCV dataset
│   └── nvda.csv.dvc          # DVC tracking pointer & MD5/SHA lineage
├── evidence/
│   ├── predictions.jsonl     # Persistent prediction envelopes & central receipts
│   ├── agent_events.jsonl    # Local autonomous decision & lifecycle trace
│   ├── agent_receipts.jsonl  # Central /v1/agent-events submission receipts
│   └── slack_alert_delivery.json # Redacted Alertmanager-to-Slack delivery proof
├── models/
│   └── model_manifest.json   # Active model version, SHA-256, cutoff date, MLflow run ID
├── monitoring/
│   ├── prometheus/           # prometheus.yml & alert_rules.yml
│   ├── alertmanager/         # alertmanager.yml (Slack webhook routing)
│   └── grafana/              # Provisioned datasources & NVDA MLOps dashboard JSON
├── src/
│   ├── agent/                # CentralMarketClient & AutonomousMarketAgent
│   ├── api/                  # FastAPI application (main.py) & Replay Console UI (ui.py)
│   ├── data/                 # Dataset ingestion & canonical OHLCV validation
│   ├── ml/                   # Leakage-safe features, calibrated training, drift detection
│   └── config.py             # Environment-driven runtime configuration
├── tests/
│   └── test_pipeline.py      # Data quality, leakage, contract, idempotence & drift tests
├── Dockerfile                # Multi-service container definition
├── compose.yaml              # Full stack: nvda-api, mlflow, prometheus, alertmanager, grafana
├── PLAN.md                   # Initial architecture plan & milestone evolution
├── DECISIONS.md              # Engineering alternatives, risks, policy & debugging notes
├── challenge.md              # Individualized engineering exercise & diagnostic evidence
├── prompts.jsonl             # Structured AI interaction & verification log
├── submission.json           # Submission metadata & artifact path manifest
└── README.md                 # Project documentation (this file)
```

---

## 3. Quick Start (Docker Compose)

1. **Create Runtime Environment File:**
   ```bash
   cp .env.example .env
   ```
   Configure the variables in `.env` (never commit `.env` or real tokens to Git):
   - `ROLL_NO=22i-2386`
   - `DATA_MODE=offline` (switch to `replay` for live central evaluation)
   - `DATASET_PATH=/app/data/nvda.csv`
   - `MARKET_API_URL`, `MARKET_API_TOKEN`, `SESSION_ID` (supplied at replay time)
   - `SLACK_WEBHOOK_URL` (private incoming webhook for Alertmanager)

2. **Build and Start the Full Stack:**
   ```bash
   docker compose up --build -d
   docker compose ps
   ```

3. **Verify Running Services:**
   - **NVDA API & Live Replay Console:** `http://localhost:8000`
   - **MLflow Tracking UI:** `http://localhost:5000`
   - **Prometheus UI:** `http://localhost:9090`
   - **Alertmanager UI:** `http://localhost:9093`
   - **Grafana Dashboard:** `http://localhost:3000`

4. **Stop Services (Preserving Named Volumes & Evidence):**
   ```bash
   docker compose down
   ```

---

## 4. Training & Testing Commands

- **Run Complete Automated Test Suite (`pytest`):**
  ```bash
  pytest -v
  ```
  Covers:
  1. `test_data_quality_validation` — rejects negative volume, OHLC bounds violations, NaNs, and duplicate dates.
  2. `test_no_future_leakage` — verifies bit-identical features at `t` regardless of `t+1` mutations and enforces `trained_through <= as_of`.
  3. `test_prediction_contract_and_endpoints` — validates `PREDICTED` / `ABSTAINED` JSON schema, canonical SHA-256 hashes, and FastAPI endpoints.
  4. `test_duplicate_event_idempotence` — ensures repeated `OPEN` polls reuse persisted receipts without duplicate submissions.
  5. `test_drift_and_retrain_promotion_rejection` — verifies drift trigger, candidate promotion on Brier improvement, and fallback preservation on degraded candidates.

- **Train & Register Model Artifact (`MLflow` + `model_manifest.json`):**
  ```bash
  python -m src.ml.train
  ```

---

## 5. REST API & Observability Reference

### Student-Hosted Endpoints (`:8000`)

| Method & Path | Response / Behavior |
| :--- | :--- |
| `GET /` | Interactive **NVDA Market Intelligence** console & central server connection modal |
| `GET /health` | `200 OK` — `{"status": "ok", "roll_no": "22i-2386"}` |
| `GET /ready` | `200 OK` when active model artifact is loaded (`503` if uninitialized) |
| `GET /prediction/latest` | Latest `PREDICTED` or `ABSTAINED` JSON envelope (`404` before first event) |
| `GET /agent/status` | Live agent state, last action, event ID, active model version, drift status, and receipt ID |
| `GET /metrics` | Prometheus exposition format (`nvda_predictions_total`, `nvda_data_validation_failures_total`, `nvda_drift_detected`, `nvda_model_retrains_total`, `nvda_prediction_latency_seconds`, `nvda_submission_failures_total`) |

---

## 6. Commercial & Operational Limitations

1. **Simulated Research Signal Only (No Investment Advice or Execution):** The API outputs calibrated next-session directional probabilities (`UP` / `DOWN`) for equity research workflows. Equity returns are noisy and non-stationary; historical out-of-sample calibration does not guarantee future profitability.
2. **Daily OHLCV Information Boundary:** All features are derived strictly from daily adjusted OHLCV bars (`BARS_LIMIT <= 1500`). Intraday order-book dynamics, earnings announcements, options flow, and macroeconomic news shocks are outside the model's input horizon.
3. **Abstention Under Data Corruption & Cold-Start Regime Shifts:** When incoming replay snapshots violate OHLCV integrity (`INVALID_DATA`) or lack sufficient history (`INSUFFICIENT_DATA`), the service prioritizes safety and emits an explicit `ABSTAINED` envelope rather than fabricating observations. Following abrupt structural market shifts (`PSI > 0.25`), candidate retraining requires enough clean matured transitions to satisfy calibration quality gates before replacing the serving model.
## Quick Links & Deployment Inspection

- **GitHub Repository:** https://github.com/Umama123/nvda-22i-2386
- **Published Container Image (GHCR):** https://github.com/Umama123/nvda-22i-2386/pkgs/container/nvda-22i-2386
- **GitHub Actions CI/CD Runs:** https://github.com/Umama123/nvda-22i-2386/actions

### Local Service Endpoints (after `docker compose up --build -d`)
- **Live Replay Console & Status Dashboard:** http://localhost:8000/
- **Interactive API Docs (Swagger UI):** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/health
- **Readiness Check:** http://localhost:8000/ready
- **Agent Status:** http://localhost:8000/agent/status
- **Prometheus Metrics:** http://localhost:8000/metrics
- **Prometheus UI:** http://localhost:9090
- **Grafana Dashboard:** http://localhost:3000
## Live Links & Deployment Inspection

- **Live Public Preview (Dashboard & Replay Console):** `https://<your-devtunnel-id>-8000.inc1.devtunnels.ms/`
- **Interactive API Docs (Swagger UI):** `https://<your-devtunnel-id>-8000.inc1.devtunnels.ms/docs`
- **Published Container Image (GHCR):** https://github.com/Umama123/nvda-22i-2386/pkgs/container/nvda-22i-2386


### Local Docker Compose Inspection (Official Grading Setup)
```bash
cp .env.example .env
docker compose up --build -d
# Dashboard: http://localhost:8000/ | Swagger: http://localhost:8000/docs
