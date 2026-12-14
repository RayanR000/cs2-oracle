#!/usr/bin/env bash
# Sparse clone of the ops partitions from cs2-oracle-data (~230 MB, ~1 min), for read-only
# experiments. The local cs2-oracle-data checkout runs weeks behind CI, so reads on it are stale.
#
#   backend/scripts/fetch_ops.sh [DEST]          # DEST defaults to ./data-ops (re-run to refresh)
#
# Then point a script at it: `from db import parquet; parquet.OPS_DIR = Path("<DEST>/price-archive/ops")`.
# Reads only. Never push from this clone: only CI writes the data repo.
set -euo pipefail
dest="${1:-data-ops}"
if [ -d "$dest/.git" ]; then
  git -C "$dest" fetch --depth 1 --filter=blob:none origin
  git -C "$dest" reset --hard FETCH_HEAD
else
  git clone --depth 1 --filter=blob:none --sparse https://github.com/RayanR000/cs2-oracle-data.git "$dest"
  git -C "$dest" sparse-checkout set price-archive/ops
fi
git -C "$dest" log --oneline -1
du -sh "$dest/price-archive/ops"
