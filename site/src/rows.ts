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

const short = (iso: string) => {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
}

/** The scored dates behind a horizon's column, e.g. "Nov 14 – Dec 13", or null when it is unknown. */
export function windowLabel(acc: Accuracy, horizon: number): string | null {
  const w = acc.windows?.[String(horizon)]
  return w ? `${short(w.start)} – ${short(w.end)}` : null
}
