#!/usr/bin/env bash
# Fast local retrain for SCREENING a change, not for any number you will quote.
#
# Trains one horizon on a trimmed row budget, into a scratch model dir, so the
# deployed artifact in models/saved_models/ is never touched. Use it to ask "does my change
# run end to end and move the number the right way" in minutes; confirm anything that
# matters with a full retrain or the CI dispatch.
#
#   scripts/smoke_retrain.sh                 # h=3, defaults below
#   HORIZONS=7 scripts/smoke_retrain.sh      # another horizon (3|7|14|30, comma list ok)
#   SMOKE_ROWS=100000 SMOKE_CV_ROWS=30000 scripts/smoke_retrain.sh
#   SMOKE_ENV="FEATURE_NATIVE_NAN=1 ANOMALY_GBM=1" scripts/smoke_retrain.sh   # extra flags
#
# NOT valid for: skill verdicts (PT test), q_hat, coverage, or any A/B read. CV is thinned
# (CV_MAX_TRAIN_ROWS=60k per fold vs 300k) and q_hat swings +-26% on fold composition alone
# (retrain-cost-profile note), so compare only a change against a control run THROUGH THIS
# SAME SCRIPT with the same settings.
set -euo pipefail
cd "$(dirname "$0")/.."

HORIZONS="${HORIZONS:-3}"
OUT="${SMOKE_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/smoke_retrain.XXXXXX")}"
LOG="$OUT/smoke.log"

export FORECAST_MODEL_DIR="$OUT/models"
export TRAIN_HORIZONS="$HORIZONS"
export TRAIN_FEATURE_ROWS="${SMOKE_ROWS:-200000}"
export TRAIN_HORIZON_MAX_ROWS="${SMOKE_ROWS:-200000}"
export CV_MAX_TRAIN_ROWS="${SMOKE_CV_ROWS:-60000}"
export CV_STEP_DAYS="${SMOKE_CV_STEP:-150}"
export SKIP_REGIMES=1 CV_DIAGNOSTIC_CLASSIFIER=0
export FORCE_RETRAIN=1

# shellcheck disable=SC2086
[ -n "${SMOKE_ENV:-}" ] && export $SMOKE_ENV

echo "smoke retrain: horizons=$HORIZONS rows=$TRAIN_FEATURE_ROWS out=$OUT"
start=$(date +%s)
venv/bin/python scripts/forecast_prices.py --train-only >"$LOG" 2>&1 || { echo "FAILED, tail of $LOG:"; tail -25 "$LOG"; exit 1; }
echo "done in $(( $(date +%s) - start ))s  (log: $LOG)"
grep -E "\[timing\]|q_hat=|rank_ic|mean_rank_ic|Pesaran|verdict" "$LOG" | tail -20 || true
# Notes: TRAIN_DAYS_BACK is deliberately NOT set -- it did not narrow the CV frame when tried
# (730 vs 900 gave identical folds), so a knob for it would only look like it works. Keep
# CV_STEP_DAYS at 150 or CV falls to the single-holdout path and skips the stage most likely
# to break. Same settings twice give identical q_hat / rank IC (deterministic).
