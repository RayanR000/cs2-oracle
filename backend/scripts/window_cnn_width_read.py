#!/usr/bin/env python3
"""Does a CNN on the raw price window beat the tabular PyTorch width arm?

Instrument for `docs/research/2026-12-10-window-cnn-width-preregistration.md`. The fit rows, calibration
rows, target `z`, band construction, per-horizon scale and multiplier baseline are those of the 12-09
quantile-width prereg (`quantile_width_read`); this script adds a window branch and the bars for it.

    --freeze DIR       fit three seeds once, average them in z space, calibrate k_h, write the artifact
                       (net_<seed>.pt, config.json) and print its SHA256. Commit that hash before any read.
    --read --horizon H load ONLY the frozen artifact (and the frozen tabular PyTorch arm as the rival) and
                       score the first WINDOW_DATES scoreable forecast dates on or after 2026-12-10.
                       Refuses to run early. Never writes.

Per primary horizon (h=3, h=7) the verdict is PASS | NO_GAIN_OVER_TABULAR_NN | KILL | UNDERPOWERED.

    OMP_NUM_THREADS=1 venv/bin/python -m scripts.window_cnn_width_read --freeze OUT --archive-dir ARCHIVE
    OMP_NUM_THREADS=1 venv/bin/python -m scripts.window_cnn_width_read --read --horizon 3 \
        --artifact OUT --nn-artifact docs/research/artifacts/quantile-width-nn-clean-2026-12-09 --archive-dir ARCHIVE

The torch + LightGBM deadlock on macOS applies when both load in one process, hence the thread settings.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts import quantile_width_nn as qn
from scripts import quantile_width_read as qw

WINDOW = 60
VOL_N = 20
VOL_MIN = 10
FFILL_LIMIT = 5
CLIP = 30.0
VOL_FLOOR = 1e-4
SEEDS = (20261210, 20261211, 20261212)
WINDOW_START = date(2026, 12, 10)
CONFIG = replace(qw.DEFAULT_CONFIG, window_start=WINDOW_START)
# The seven composition-break days logged by the 2026-10-05 break-aware A/B (2026-01-01, 03-22, 04-16, 07-09..12).
BREAKS = frozenset(
    {date(2026, 1, 1), date(2026, 3, 22), date(2026, 4, 16)} | {date(2026, 7, d) for d in (9, 10, 11, 12)}
)
CNN = dict(c1=16, c2=32, k=5, hidden=(64, 32), dropout=0.1)
FIT = dict(lr=2e-3, weight_decay=1e-4, epochs=8, batch=4096, z_clip=8.0)

BAR_RATIO_RIVAL = 1.0
BAR_RATIO_PLACEBO = 1.0


# --- windows -------------------------------------------------------------------------------------


def build_windows(voted: pd.DataFrame, pairs: pd.DataFrame, breaks=BREAKS):
    """(n, 2, WINDOW) float32 windows and the vol20 of each (slug, date) pair, aligned to `pairs`.

    `voted` has item_id (the slug), date, price. `pairs` has slug, date, base. Channel 0 is
    `(price - base) / (vol20 * base)` clipped to +-CLIP, forward-filled up to FFILL_LIMIT days; channel 1 is 1
    only where the day is a real observation. Cells before the latest break day inside the window are zero in
    both channels. vol20 is the std of consecutive-observation log returns over the last VOL_N returns; NaN
    when fewer than VOL_MIN exist.
    """
    n = len(pairs)
    W = np.zeros((n, 2, WINDOW), dtype=np.float32)
    vol = np.full(n, np.nan)
    pos = {i: k for k, i in enumerate(pairs.index)}
    voted = voted.assign(date=pd.to_datetime(voted["date"]))
    by_slug = {
        s: g.sort_values("date").drop_duplicates("date").set_index("date")["price"].astype(float)
        for s, g in voted.groupby("item_id")
    }
    break_ts = sorted(pd.Timestamp(b) for b in breaks)
    for slug, g in pairs.groupby("slug"):
        s = by_slug.get(slug)
        if s is None or s.empty:
            continue
        days = pd.date_range(
            pd.Timestamp(g["date"].min()) - pd.Timedelta(WINDOW - 1, unit="D"), pd.Timestamp(g["date"].max())
        )
        full = s.reindex(days)
        filled = full.ffill(limit=FFILL_LIMIT).to_numpy()
        seen = full.notna().to_numpy()
        index = {d: k for k, d in enumerate(days)}
        obs_px, obs_ix = s.to_numpy(), s.index
        for row_id, d, base in zip(g.index, g["date"], g["base"], strict=True):
            d = pd.Timestamp(d)
            end = obs_ix.searchsorted(d, side="right")
            tail = obs_px[max(0, end - VOL_N - 1) : end]
            if len(tail) < VOL_MIN + 1:
                continue
            v = max(float(np.std(np.diff(np.log(tail)), ddof=1)), VOL_FLOOR)
            k = index[d]
            vals, ok = filled[k - WINDOW + 1 : k + 1].copy(), seen[k - WINDOW + 1 : k + 1].copy()
            inside = [b for b in break_ts if d - pd.Timedelta(WINDOW - 1, unit="D") <= b <= d]
            if inside:
                cut = (inside[-1] - (d - pd.Timedelta(WINDOW - 1, unit="D"))).days
                vals[:cut], ok[:cut] = np.nan, False
            norm = np.where(np.isnan(vals), 0.0, np.clip((vals - base) / (v * base), -CLIP, CLIP))
            W[pos[row_id], 0], W[pos[row_id], 1], vol[pos[row_id]] = norm, ok.astype(np.float32), v
    return W, vol


def attach_windows(df: pd.DataFrame, voted: pd.DataFrame, id_to_slug: dict, breaks=BREAKS):
    """Rows with a window (vol20 known) plus the window array. `wi` indexes into the returned array."""
    pairs = df[["item_id", "forecast_date", "b"]].drop_duplicates(["item_id", "forecast_date"]).reset_index(drop=True)
    pairs.columns = ["item_id", "date", "base"]
    pairs["slug"] = pairs["item_id"].map(id_to_slug)
    pairs = pairs[pairs["slug"].notna()].reset_index(drop=True)
    W, vol = build_windows(voted, pairs, breaks)
    pairs["wi"] = np.arange(len(pairs))
    pairs["has_window"] = np.isfinite(vol)
    pairs["lvol"] = np.log(np.where(np.isfinite(vol), vol, 1.0))
    out = df.merge(
        pairs[["item_id", "date", "wi", "has_window", "lvol"]],
        left_on=["item_id", "forecast_date"],
        right_on=["item_id", "date"],
        how="inner",
    )
    dropped = len(df) - int(out["has_window"].sum())
    out = out[out["has_window"]].drop(columns=["date", "has_window"]).reset_index(drop=True)
    return out, W, dropped


def tab(d: pd.DataFrame, mean: dict | None = None, std: dict | None = None):
    """The 12-09 tabular design plus log(vol20). The window is scaled by vol20, so without this input the
    net could not see how volatile the item is right now; the shuffled-window placebo keeps each row's own."""
    xt, mean, std = qn.design(d, mean, std)
    lv = d["lvol"].to_numpy(float)
    if "lvol" not in mean:
        mean["lvol"], std["lvol"] = float(lv.mean()), float(lv.std()) or 1.0
    return np.hstack([xt, ((lv - mean["lvol"]) / std["lvol"])[:, None]]).astype(np.float32), mean, std


# --- network -------------------------------------------------------------------------------------


def _net(n_tab: int):
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    class WindowNet(nn.Module):
        def __init__(self):
            super().__init__()
            self.c1 = nn.Conv1d(2, CNN["c1"], CNN["k"], padding=CNN["k"] // 2)
            self.c2 = nn.Conv1d(CNN["c1"], CNN["c2"], CNN["k"], stride=2, padding=CNN["k"] // 2)
            h1, h2 = CNN["hidden"]
            self.mlp = nn.Sequential(
                nn.Linear(n_tab + 2 * CNN["c2"], h1),
                nn.ReLU(),
                nn.Dropout(CNN["dropout"]),
                nn.Linear(h1, h2),
                nn.ReLU(),
                nn.Linear(h2, 2),
            )

        def forward(self, xt, xw):
            c = F.relu(self.c2(F.relu(self.c1(xw))))
            o = self.mlp(torch.cat([xt, c.mean(2), c.amax(2)], 1))
            return o[:, 0], o[:, 0] + F.softplus(o[:, 1])

    return WindowNet()


def fit_net(Xt: np.ndarray, Xw: np.ndarray, z: np.ndarray, seed: int):
    import torch

    torch.manual_seed(seed)
    torch.set_num_threads(1)
    net = _net(Xt.shape[1])
    opt = torch.optim.AdamW(net.parameters(), FIT["lr"], weight_decay=FIT["weight_decay"])
    xt, xw = torch.tensor(Xt), torch.tensor(Xw)
    y = torch.tensor(np.clip(z, -FIT["z_clip"], FIT["z_clip"]).astype(np.float32))
    g = torch.Generator().manual_seed(seed)
    for _ in range(FIT["epochs"]):
        net.train()
        perm = torch.randperm(len(y), generator=g)
        for i in range(0, len(y), FIT["batch"]):
            b = perm[i : i + FIT["batch"]]
            lo, hi = net(xt[b], xw[b])
            loss = qn._pinball(lo, y[b], qw.QUANTILES[0]) + qn._pinball(hi, y[b], qw.QUANTILES[1])
            opt.zero_grad()
            loss.backward()
            opt.step()
    net.eval()
    return net


def _predict(nets, Xt: np.ndarray, Xw: np.ndarray):
    """Seed-averaged (z_lo, z_hi)."""
    import torch

    los, his = [], []
    with torch.no_grad():
        for net in nets:
            lo_p, hi_p = [], []
            for i in range(0, len(Xt), 16384):
                lo, hi = net(torch.tensor(Xt[i : i + 16384]), torch.tensor(Xw[i : i + 16384]))
                lo_p.append(lo.numpy())
                hi_p.append(hi.numpy())
            los.append(np.concatenate(lo_p).astype(float))
            his.append(np.concatenate(hi_p).astype(float))
    zl, zh = np.mean(los, axis=0), np.mean(his, axis=0)
    return zl, np.maximum(zh, zl + 1e-3)


# --- freeze --------------------------------------------------------------------------------------


def freeze(
    df: pd.DataFrame, W: np.ndarray, out_dir: Path, cfg: qw.Config = CONFIG, dropped: int = 0, seeds=SEEDS
) -> dict:
    """`df` is `prepare()` output after `attach_windows`. One-time: refuses to overwrite."""
    import torch

    out_dir = Path(out_dir)
    if (out_dir / "config.json").exists():
        raise FileExistsError(f"{out_dir} already holds a frozen artifact; the freeze is one-time")
    train, cal = qw.freeze_panels(df, cfg)
    Xt, mean, std = tab(train)
    nets = [fit_net(Xt, W[train["wi"].to_numpy()], train["z"].to_numpy(), s) for s in seeds]
    k = {}
    for h in qw.MODEL_HORIZONS:
        ch = cal[cal["h"] == h]
        zl, zh = _predict(nets, tab(ch, mean, std)[0], W[ch["wi"].to_numpy()])
        mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3)
        k[h] = float(np.quantile(np.abs(ch["z"].to_numpy() - mid) / half, qw.TARGET))
    mult, pooled = qw.multiplier_baseline(cal)
    out_dir.mkdir(parents=True, exist_ok=True)
    for s, net in zip(seeds, nets, strict=True):
        torch.save(net.state_dict(), out_dir / f"net_{s}.pt")
    meta = {
        "arm": "window-cnn",
        "config": {a: str(v) for a, v in asdict(cfg).items()},
        "mean": mean,
        "std": std,
        "n_tab": int(Xt.shape[1]),
        "seeds": list(seeds),
        "k": k,
        "multiplier": mult,
        "multiplier_pooled": pooled,
        "fit_rows": len(train),
        "cal_rows": len(cal),
        "rows_dropped_no_window": int(dropped),
        "window": WINDOW,
        "breaks": sorted(b.isoformat() for b in BREAKS),
        "cnn": {a: list(v) if isinstance(v, tuple) else v for a, v in CNN.items()},
        "fit": FIT,
        "torch": torch.__version__,
    }
    (out_dir / "config.json").write_text(json.dumps(meta, indent=2, sort_keys=True))
    meta["sha256"] = artifact_hash(out_dir)
    return meta


def artifact_hash(art: Path) -> str:
    h = hashlib.sha256()
    meta = json.loads((Path(art) / "config.json").read_text())
    h.update((Path(art) / "config.json").read_bytes())
    for s in meta["seeds"]:
        h.update(weights_bytes(Path(art) / f"net_{s}.pt"))
    return h.hexdigest()


def weights_bytes(path: Path) -> bytes:
    """Weight values only, independent of how torch serialises the file."""
    import torch

    sd = torch.load(path, weights_only=True)
    return b"".join(n.encode() + sd[n].numpy().tobytes() for n in sorted(sd))


class WindowArtifact(qw.Artifact):
    """Frozen seed ensemble with the LightGBM artifact's interface. `bind` supplies the window array."""

    def __init__(self, path: Path):
        import torch

        self.path = Path(path)
        self.meta = json.loads((self.path / "config.json").read_text())
        self.k = {int(h): v for h, v in self.meta["k"].items()}
        self.mult = self.meta["multiplier"]
        self.pooled = {int(h): v for h, v in self.meta["multiplier_pooled"].items()}
        self.nets = []
        for s in self.meta["seeds"]:
            net = _net(self.meta["n_tab"])
            net.load_state_dict(torch.load(self.path / f"net_{s}.pt", weights_only=True))
            net.eval()
            self.nets.append(net)
        self.W: np.ndarray | None = None

    def bind(self, W: np.ndarray) -> WindowArtifact:
        self.W = W
        return self

    def model_band(self, d: pd.DataFrame, h: int):
        if self.W is None:
            raise RuntimeError("bind() the window array before scoring")
        xt = tab(d, self.meta["mean"], self.meta["std"])[0]
        return _predict(self.nets, xt, self.W[d["wi"].to_numpy()])


# --- read ----------------------------------------------------------------------------------------


def _permuted(w: pd.DataFrame, rng) -> pd.DataFrame:
    """Windows permuted across rows within the same forecast date: tabular inputs keep their own row."""
    out = w.copy()
    wi = out["wi"].to_numpy().copy()
    for idx in w.groupby("forecast_date").indices.values():
        wi[idx] = wi[rng.permutation(idx)]
    out["wi"] = wi
    return out


def placebo_scores(art: WindowArtifact, w: pd.DataFrame, h: int, n_perm: int, rng) -> np.ndarray:
    """Row-wise interval score of the arm with permuted windows, averaged over permutations."""
    total = np.zeros(len(w))
    for _ in range(n_perm):
        wp = _permuted(w, rng)
        lo, hi = art.model_interval(wp, h)
        total += qw._score(w, lo, hi)
    return total / n_perm


def matched_ratio(w: pd.DataFrame, art, rival, h: int) -> float:
    """Interval-score ratio art / rival after rescaling both to exactly 80% window coverage (descriptive)."""
    scores = []
    for a in (art, rival):
        zl, zh = a.model_band(w, h)
        mid, half = (zl + zh) / 2, np.maximum((zh - zl) / 2, 1e-3)
        kappa = float(np.quantile(np.abs(w["z"].to_numpy() - mid) / half, qw.TARGET))
        lo, hi = qw._scaled(zl, zh, kappa)
        lo, hi = w["b"].to_numpy() * (1 + lo * w["hw"].to_numpy()), w["b"].to_numpy() * (1 + hi * w["hw"].to_numpy())
        scores.append(qw._score(w, lo, hi).sum())
    return scores[0] / scores[1]


def _ratio_ci(num: np.ndarray, den: np.ndarray, dates: np.ndarray, block: int, n_boot: int, rng):
    t = pd.DataFrame({"d": dates, "n": num, "m": den}).groupby("d").sum().sort_index()
    agg = t.to_numpy()
    n = len(agg)
    block = max(1, min(block, n))
    nb = int(np.ceil(n / block))
    draws = np.empty(n_boot)
    for b in range(n_boot):
        starts = rng.integers(0, n - block + 1, size=nb)
        idx = np.concatenate([np.arange(s, s + block) for s in starts])[:n]
        draws[b] = agg[idx, 0].sum() / agg[idx, 1].sum()
    return float(agg[:, 0].sum() / agg[:, 1].sum()), qw.interval(draws)


def verdict(res: dict) -> str:
    """PASS | NO_GAIN_OVER_TABULAR_NN | KILL | UNDERPOWERED for one primary horizon."""
    if abs(res["coverage"] - 100 * qw.TARGET) > qw.COVERAGE_TOL_PP:
        return "KILL"
    lo_m, hi_m = res["ci"]["ratio_mult"]
    if lo_m <= 1.0 <= hi_m:
        return "KILL"
    core = (
        res["ratio_served"] <= qw.BAR_RATIO_SERVED
        and res["ci"]["ratio_served"][1] < 1.0
        and res["ratio_mult"] <= qw.BAR_RATIO_MULT
        and hi_m < 1.0
        and abs(res["gap"]) <= qw.BAR_GAP_PP
        and res["ratio_wp"] < BAR_RATIO_PLACEBO
        and res["ci_wp"][1] < 1.0
    )
    if not core:
        return "UNDERPOWERED"
    rival_ok = res["ratio_rival"] <= BAR_RATIO_RIVAL and res["ci"]["ratio_rival"][1] < 1.0
    return "PASS" if rival_ok else "NO_GAIN_OVER_TABULAR_NN"


def overall(verdicts: dict[int, str]) -> str:
    v = [verdicts.get(h, "MISSING") for h in qw.PRIMARY_HORIZONS]
    if "KILL" in v:
        return "KILL"
    if all(x == "PASS" for x in v):
        return "PASS"
    if "MISSING" in v:
        return "INCOMPLETE"
    if all(x in ("PASS", "NO_GAIN_OVER_TABULAR_NN") for x in v):
        return "NO_GAIN_OVER_TABULAR_NN"
    return "UNDERPOWERED"


def read_horizon(
    df: pd.DataFrame, W: np.ndarray, art: WindowArtifact, rival, h: int, cfg: qw.Config = CONFIG, seed: int = qw.SEED
) -> dict:
    """Score one horizon. `refused` is set when the window is short (nothing else is computed)."""
    w, n_dates = qw.window_rows(df, h, cfg)
    if n_dates < cfg.window_dates:
        return {"horizon": h, "refused": True, "dates": n_dates, "need": cfg.window_dates}
    art.bind(W)
    res = qw.read_horizon(df, art, h, cfg, seed, rival=rival)
    rng = np.random.default_rng(seed + 1)
    mlo, mhi = art.model_interval(w, h)
    p_is = placebo_scores(art, w, h, qw.N_PLACEBO, rng)
    res["ratio_wp"], res["ci_wp"] = _ratio_ci(
        qw._score(w, mlo, mhi), p_is, w["forecast_date"].to_numpy(), h, qw.N_BOOT, rng
    )
    res["matched_ratio_vs_rival"] = matched_ratio(w, art, rival, h)
    res["verdict"] = verdict(res) if h in qw.PRIMARY_HORIZONS else "REPORT_ONLY"
    return res


def render(res: dict) -> str:
    h = res["horizon"]
    if res["refused"]:
        return f"h={h}: REFUSED. {res['dates']} scoreable window dates, need {res['need']}. Nothing computed."
    pct = int(qw.CI * 100)
    ci = res["ci"]
    return "\n".join(
        [
            f"h={h}: {res['dates']} window dates",
            f"coverage  W {res['coverage']:.1f}%  served {res['cov_served']:.1f}%  multiplier {res['cov_mult']:.1f}%",
            f"width     W {res['width_model']:.3f}  served {res['width_served']:.3f}",
            f"score ratio vs served       {res['ratio_served']:.3f}  {pct}% CI [{ci['ratio_served'][0]:.3f}, {ci['ratio_served'][1]:.3f}]",
            f"score ratio vs multiplier   {res['ratio_mult']:.3f}  {pct}% CI [{ci['ratio_mult'][0]:.3f}, {ci['ratio_mult'][1]:.3f}]",
            f"score ratio vs tabular NN   {res['ratio_rival']:.3f}  {pct}% CI [{ci['ratio_rival'][0]:.3f}, {ci['ratio_rival'][1]:.3f}]",
            f"score ratio vs shuffled windows {res['ratio_wp']:.3f}  {pct}% CI [{res['ci_wp'][0]:.3f}, {res['ci_wp'][1]:.3f}]",
            f"at matched 80% coverage, W / tabular NN = {res['matched_ratio_vs_rival']:.3f} (descriptive)",
            f"tier gap G = {res['gap']:+.1f}pp; W coverage by tier "
            + ", ".join(f"{t}: {c:.1f}%" for t, c in res["tier_cov"].items()),
            f"verdict: {res['verdict']}",
        ]
    )


# --- driver --------------------------------------------------------------------------------------


def load_panel(archive_dir: Path):
    """Outcome frame with windows attached, the window array and the dropped-row count."""
    from backtest.price_resolution import load_voted_prices
    from db import ops_store

    read = ops_store.reader(("forecast_outcomes", "item_forecasts", "items"))
    df = qw.prepare(qw.load_frame(read))
    id_to_slug = {r.id: r.item_id for r in read("SELECT id, item_id FROM items")}
    slugs = sorted({id_to_slug[i] for i in df["item_id"].unique() if i in id_to_slug})
    voted = load_voted_prices(
        archive_dir, slugs, df["forecast_date"].min(), df["forecast_date"].max(), max_span_days=WINDOW + FFILL_LIMIT
    )
    return attach_windows(df, voted, id_to_slug)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze", metavar="DIR")
    mode.add_argument("--read", action="store_true")
    ap.add_argument("--horizon", type=int, choices=qw.PRIMARY_HORIZONS + qw.REPORTED_HORIZONS)
    ap.add_argument("--artifact", metavar="DIR")
    ap.add_argument("--nn-artifact", metavar="DIR", help="the frozen tabular PyTorch arm (the rival)")
    ap.add_argument("--archive-dir", metavar="DIR", required=True)
    args = ap.parse_args(argv)
    df, W, dropped = load_panel(Path(args.archive_dir))
    if args.freeze:
        meta = freeze(df, W, Path(args.freeze), dropped=dropped)
        print(
            f"frozen: fit {meta['fit_rows']:,} rows, calibration {meta['cal_rows']:,} rows, {dropped:,} rows dropped (no window), k={meta['k']}"
        )
        print(f"sha256 {meta['sha256']}")
        return 0
    if args.horizon is None or not args.artifact or not args.nn_artifact:
        ap.error("--read needs --horizon, --artifact and --nn-artifact")
    res = read_horizon(df, W, WindowArtifact(Path(args.artifact)), qn.NNArtifact(Path(args.nn_artifact)), args.horizon)
    print(render(res))
    return 2 if res["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
