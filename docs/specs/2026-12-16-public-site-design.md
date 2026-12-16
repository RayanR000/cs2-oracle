# Public site: design

**Date:** 2026-12-16 · **Status:** approved by the user (short design) · **Size:** small project

## Intent

Make CS2 Oracle a product people can use: a public site where a trader looks up an item and sees where its price
will probably land in 3, 7, 14 and 30 days, beside an honest record of how often past ranges were right. It also
serves as a portfolio piece, so it must read well to someone who has never seen the pipeline. The user asked to
keep it simple.

## Goals

- Item search, an item page with today's price and the range at each horizon, and an accuracy page.
- Updated nightly with no manual step.
- No server, no database, no running cost.

## Non-goals

- Accounts, portfolios, alerts, price-history charts across sources, or trading advice.
- Live prices. The site shows "as of <date>" everywhere, never a ticker.
- Sub-$1 items. They are outside the scored cohort, so they are not shown.

## Anti-goals (failure even if it works)

- Claiming accuracy we have not measured, or hiding bad weeks. Accuracy is the dollar-basis hit rate from the scored
  panel, shown by price tier and over time (`docs/product.md`, Positioning).
- Any up/down call or directional hit rate. This is a range forecaster (`docs/changelog/2026-08-15-cs2-oracle-is-a-range-forecaster.md`).

## Approaches considered

1. **Static site rebuilt nightly (chosen).** An export step writes JSON, and a static frontend reads it. It is free,
   has nothing to keep running, and fits data that changes once a day.
2. **API server plus frontend (for example FastAPI on Railway).** It adds a running service and cost for no gain on daily data.
3. **Streamlit-style dashboard.** It is quickest to build, but it looks generic and loads slowly. That is weak for both a product and a portfolio piece.

## Design

- **Export** (`backend/scripts/export_site.py`): it reads the ops partitions through `db/ops_store.py`. For the latest
  `forecast_date`, it takes `item_forecasts` for served items at or above $1: `price_low/mid/high` and `current_price` per horizon.
  It writes `site/public/data/items.json`, a search index of slug, name and current price, plus one
  `site/public/data/item/<id>.json` per item. It also writes `accuracy.json`, the hit rate by tier and horizon over the
  last 30 scored dates plus a weekly series, read from the scored `forecast_outcomes` partitions.
- **Frontend** (`site/`, Vite + React + a small chart library): three routes.
  - Home: search, plus a headline accuracy card.
  - Item page: as sketched below.
  - Accuracy page: hit rate by tier and horizon, and a weekly line against the 80% target.
- **Deploy:** a separate workflow, `site.yml`, runs after each successful `backtest-accuracy.yml` run (the last link
  of the nightly chain). It runs the export, builds, and publishes to GitHub Pages from the public `cs2-oracle` repo, so a
  site failure cannot fail the chain. (This changed from the first draft's step inside `backtest-accuracy.yml`.) The
  data repo stays private; only the exported JSON is public.

```
AK-47 | Redline (Field-Tested)        $14.20  · as of Dec 16
───────────────────────────────────────────────
 3 days   $13.10 ── $15.40
 7 days   $12.60 ── $16.10
14 days   $12.00 ── $16.90
30 days   $11.20 ── $18.00
Past ranges for $5–20 items were right 76% of the time (last 30 days; target 80%)
```

## Left to the builder

The chart library, visual style (use `docs/product.md` Brand Commitments as input), search implementation
(client-side over `items.json`), item URL scheme, and how a failed export behaves. The last site should stay up, and the
step should not fail the nightly chain.
