import { formatUsd, HORIZONS, TIER_LABEL, type Accuracy, type ItemDetail } from './data'

export type RangeRow = { horizon: number; label: string; low: string | null; high: string | null }

/** One row per horizon (3, 7, 14, 30), with null low/high when that horizon was not forecast. */
export function rangeRows(item: ItemDetail): RangeRow[] {
  return HORIZONS.map((h) => {
    const r = item.ranges[String(h)]
    return { horizon: h, label: `${h} days`, low: r ? formatUsd(r.low) : null, high: r ? formatUsd(r.high) : null }
  })
}

/** The measured hit rate for a tier at a horizon, in words, or an honest "not enough" when it is unscored. */
export function accuracyLine(acc: Accuracy, tier: number, horizon: number): string {
  const rate = acc.by_tier[String(horizon)]?.[String(tier)]
  const label = TIER_LABEL[tier] ?? 'these'
  if (rate == null) return `Not enough scored forecasts yet for ${label} items`
  return `Past ${horizon}-day ranges for ${label} items were right ${Math.round(rate * 100)}% of the time (last ${acc.window_dates} days; target 80%)`
}
