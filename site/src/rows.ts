import { formatUsd, HORIZONS, TIER_LABEL, type Accuracy, type ItemDetail } from './data'

export type RangeRow = { horizon: number; label: string; low: string | null; high: string | null; wide: string | null }

/** One row per horizon (3, 7, 14, 30), with null low/high when that horizon was not forecast and a null
 * wide (95%) range when there is no 95% range for it. */
export function rangeRows(item: ItemDetail): RangeRow[] {
  return HORIZONS.map((h) => {
    const r = item.ranges[String(h)]
    const wide = r && r.low95 != null && r.high95 != null ? `${formatUsd(r.low95)} – ${formatUsd(r.high95)}` : null
    return { horizon: h, label: `${h} days`, low: r ? formatUsd(r.low) : null, high: r ? formatUsd(r.high) : null, wide }
  })
}

/** The measured hit rate for a tier at a horizon, in words, or an honest "not enough" when it is unscored. */
export function accuracyLine(acc: Accuracy, tier: number, horizon: number): string {
  const rate = acc.by_tier[String(horizon)]?.[String(tier)]
  const label = TIER_LABEL[tier] ?? 'these'
  if (rate == null) return `Not enough scored forecasts yet for ${label} items`
  const line = `Past ${horizon}-day ranges for ${label} items were right ${Math.round(rate * 100)}% of the time (last ${acc.window_dates} days; target 80%)`
  const wide = acc.by_tier_95?.[String(horizon)]?.[String(tier)]
  return wide == null ? line : `${line}; the 95% range, ${Math.round(wide * 100)}%`
}

/** The measured record of new releases, in words. They are scored apart from the price groups. */
export function newReleaseLine(acc: Accuracy): string {
  const r = acc.new_releases
  if (!r || r.hit_rate == null) return 'Not enough scored forecasts yet for new releases'
  const pct = (v: number) => `${Math.round(v * 100)}%`
  const line = `Past ${r.horizon}-day ranges for new releases were right ${pct(r.hit_rate)} of the time over the last ${acc.window_dates} scored days`
  const recent = r.recent_hit_rate == null ? '' : `, and ${pct(r.recent_hit_rate)} over the last ${r.recent_dates}`
  const wide = r.hit_rate_95 == null ? '' : `; the 95% range, ${pct(r.hit_rate_95)}`
  return `${line}${recent} (target 80%)${wide}`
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
