# Engineering & Policy Decisions

## 1. Dataset Normalization & Scope
- **Decision**: Filter `Name == "NVDA"` from the multi-ticker archive (`all_stocks_5yr.csv`), coerce column names to lowercase (`date,open,high,low,close,volume`), cast `volume` to integer, and sort ascending by ISO `date`.
- **Rationale**: The contract specifies NVDA-only OHLCV data without ticker columns. Filtering and canonicalizing upfront prevents schema mismatches and preserves split/dividend consistency.

## 2. Data Validation Rules (Malformation vs. Drift)
- **Rules**: Reject any batch or row with missing/non-finite OHLCV values, duplicate dates, non-chronological order, `low <= 0`, `open <= 0`, `close <= 0`, `high < max(open, close)`, `low > min(open, close)`, or `volume < 0` / fractional volume.
- **Distinction**: Structural/invariant violations trigger `INVALID_DATA` abstention and increment `nvda_data_validation_failures_total` without falsely triggering statistical drift retraining.

## 3. Feature Engineering & Leakage Prevention
- **Features**: 1d, 3d, 5d, 10d log/percentage returns; 5d and 20d rolling return volatility; close-to-SMA(5) and close-to-SMA(20) ratios; intraday spread `(high - low) / close`; close-to-open body `(close - open) / open`; and 20d rolling volume z-score.
- **Leakage Control**: Every feature at index `t` uses strictly `<= t` data. Target `y[t] = 1` iff `close[t+1] > close[t]` else `0`. The final row (`t = T`) has `y[T] = NaN` and is strictly excluded from training and validation splits.

## 4. Model Selection & Calibration
- **Decision**: Compare a regularized `LogisticRegression` baseline against a calibrated `HistGradientBoostingClassifier` (`CalibratedClassifierCV` with `TimeSeriesSplit`).
- **Rationale**: Fast CPU execution (<1s training), handles non-linear feature interactions without heavy scaling sensitivity, and produces well-calibrated probabilities directly optimized for Brier score.

## 5. Drift & Bias Detection Policy
- **Data/Feature Drift**: Two-sample Kolmogorov-Smirnov (KS) test comparing the latest 20 valid trading days against the training reference distribution across key features (1d return, 20d volatility, volume z-score). Triggered if any monitored feature has `KS statistic > 0.35` and `p-value < 0.01`.
- **Concept/Prediction Bias Drift**: Evaluated on matured labels (minimum 20 matured transitions). Triggered if rolling Brier score exceeds `0.28` or absolute calibration bias `|mean(p_hat) - mean(y_true)| > 0.15`.

## 6. Automated Retraining & Promotion Gate
- **Minimum Data Requirement**: At least `120` valid labeled historical rows are required to retrain. If fewer exist, the agent logs `RETRAIN_REQUESTED` with outcome `BLOCKED` and resumes automatically once sufficient valid rows accumulate.
- **Promotion Criteria**: Candidate model is evaluated on the most recent 25% chronological holdout window (minimum 30 transitions) using Brier score. Candidate is promoted **only if** `candidate_brier <= incumbent_brier` (or improves over baseline `0.25` when bootstrapping) and probabilities are finite in `[0, 1]`. Otherwise, `REJECT` is logged and the incumbent serving model remains active.