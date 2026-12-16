# Walk-forward comparison of width-factor variants on pre-12-14 history (EXPLORATORY; candidates chosen, then one frozen for the forward read).
# SELECTION RULE (stated before running): lowest mean |coverage-80| over tiers 1-3 and both horizons across both periods,
# subject to Winkler ratio vs served <= 1.02 in every (horizon, period).
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, ".")
import numpy as np
from db import ops_store, parquet

parquet.OPS_DIR = Path(os.environ["OPS_DIR"])
import scripts.tier_feedback_replay as m  # noqa: E402

read = ops_store.reader(("forecast_outcomes", "item_forecasts", "items"))
PERIODS = {
    "P1 10-15..11-18": (date(2026, 10, 15), date(2026, 11, 18)),
    "P2 11-19..12-05": (date(2026, 11, 19), date(2026, 12, 5)),
}
VARS = {  # name: (tiered, fit_dates, tier_floor)
    "tierless w30": (False, 30, 0.5),
    "tierless w14": (False, 14, 0.5),
    "tierless w7": (False, 7, 0.5),
    "tiered w30 f0.2": (True, 30, 0.2),
    "tiered w14 f0.2": (True, 14, 0.2),
    "tiered w7 f0.2": (True, 7, 0.2),
}
rows = []
for h in (3, 7):
    p = m.load_panel(read, h)
    real = p["tier"].to_numpy()
    alld = np.unique(p["date"].to_numpy())
    for pname, (a, b) in PERIODS.items():
        dates = alld[(alld >= np.datetime64(a)) & (alld <= np.datetime64(b))]
        inw = p["date"].isin(dates).to_numpy()
        w = p[inw]
        y, base, tier = w["y"].to_numpy(), w["base"].to_numpy(), real[inw]
        sv = m.winkler(w["lo"].to_numpy(), w["hi"].to_numpy(), y, base).sum()
        cs = m._coverage(w["lo"].to_numpy(), w["hi"].to_numpy(), y, tier)
        rows.append((h, pname, "served", cs, 1.0))
        for name, (tiered, fd, fl) in VARS.items():
            m.FIT_DATES = fd
            m.TIER_FACTOR_MIN = fl
            lo, hi = m.simulate(p, dates, real, tiered=tiered)
            rows.append((h, pname, name, m._coverage(lo, hi, y, tier), m.winkler(lo, hi, y, base).sum() / sv))
import collections  # noqa: E402

agg = collections.defaultdict(list)
ok = collections.defaultdict(lambda: True)
for h, pn, name, c, r in rows:
    dev = np.mean([abs(c[k] - 80) for k in (1, 2, 3)])
    print(
        f"h={h} {pn:16s} {name:16s} all {c['all']:.1f} t1 {c[1]:.1f} t2 {c[2]:.1f} t3 {c[3]:.1f}  |dev| {dev:5.1f}  score/served {r:.3f}"
    )
    agg[name].append(dev)
    if r > 1.02:
        ok[name] = False
print()
for name, v in sorted(agg.items(), key=lambda kv: np.mean(kv[1])):
    print(f"{name:16s} mean |dev| {np.mean(v):5.2f}  score cap {'ok' if ok[name] else 'VIOLATED'}")
