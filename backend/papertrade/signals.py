"""Per-day signals for the paper trader, built only from rows dated on or before the decision day."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

MIN_PRICE = 1.0  # the >=$1 served cohort
MAX_JUMP = 0.5  # a one-day move above this in the last JUMP_DAYS is a composite-price glitch, not a fillable move
JUMP_DAYS = 5
MIN_COVERAGE = 0.6  # share of the last 30 days with a price; the liquidity filter the width harnesses use
FORECAST_HORIZON = 7


def build_signals(prices: pd.DataFrame, day: date, forecasts: pd.DataFrame | None) -> pd.DataFrame:
    """One row per item priced on `day`: mid, ret3, cov30, eligible, plus forecast columns if given.

    `prices` has columns item_id, date, price (the voted composite). Rows after `day` are dropped
    before anything is computed, so a signal cannot see tomorrow. `forecasts` is an item_forecasts
    frame (item_slug, forecast_date, horizon_days, price_low, price_mid, price_high, current_price);
    q50_ret, band_rel and band_pos come from the `day` forecast at FORECAST_HORIZON.
    """
    ts = pd.Timestamp(day)
    p = prices[pd.to_datetime(prices["date"]) <= ts]
    wide = p.assign(date=pd.to_datetime(p["date"])).pivot_table(
        index="date", columns="item_id", values="price", aggfunc="last"
    )
    empty = pd.DataFrame(columns=["mid", "ret3", "cov30", "eligible"]).rename_axis("item")
    if wide.empty or ts not in wide.index:
        return empty
    wide = wide.reindex(pd.date_range(wide.index.min(), ts, freq="D"))
    mid = wide.loc[ts].dropna()
    back = wide.loc[ts - timedelta(days=3)] if ts - timedelta(days=3) in wide.index else pd.Series(dtype=float)
    cov30 = wide.iloc[-30:].notna().sum() / 30
    sig = pd.DataFrame({"mid": mid})
    sig["ret3"] = mid / back.reindex(mid.index) - 1
    sig["cov30"] = cov30.reindex(mid.index)
    jump = wide.pct_change(fill_method=None).abs().iloc[-JUMP_DAYS:].max().reindex(mid.index)
    sig["eligible"] = (sig["mid"] >= MIN_PRICE) & (sig["cov30"] >= MIN_COVERAGE) & ~(jump > MAX_JUMP)
    sig.index.name = "item"
    if forecasts is not None:
        f = forecasts[
            (pd.to_datetime(forecasts["forecast_date"]) == ts) & (forecasts["horizon_days"] == FORECAST_HORIZON)
        ].drop_duplicates("item_slug")
        f = f.set_index("item_slug")
        span = f["price_high"] - f["price_low"]
        sig["q50_ret"] = (f["price_mid"] / f["current_price"] - 1).reindex(sig.index)
        sig["band_rel"] = (span / f["price_mid"]).reindex(sig.index)
        sig["band_pos"] = ((f["current_price"] - f["price_low"]) / span).reindex(sig.index)
    return sig
