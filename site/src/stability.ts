import { TIER_LABEL, type Stability, type StabilityRecord } from './data'

export const STABILITY_NAME: Record<Stability, string> = { stable: 'Stable', typical: 'Typical', jumpy: 'Jumpy' }

const MEANING: Record<Stability, string> = {
  stable: 'Among the skins most likely to hold their price over the next 3 days',
  typical: 'About as steady as most skins over the next 3 days',
  jumpy: 'Among the skins most likely to move a lot over the next 3 days, up or down',
}

const pct = (v: number) => `${Math.round(v * 100)}%`

/** What the label means, with no direction in it. */
export const stabilityMeaning = (s: Stability) => `${MEANING[s]}.`

/** How often items with this label held their price, always beside the rate for every skin. */
export function stabilityLine(r: StabilityRecord | null | undefined, s: Stability = 'stable'): string | null {
  const mine = r?.rates[s]
  if (!r || mine == null || r.rates.all == null) return null
  return `Over the last ${r.n_dates} scored days, ${pct(mine)} of skins rated ${s} stayed within ${pct(r.limit)} of their price ${r.horizon} days later, against ${pct(r.rates.all)} of all skins.`
}

/** The price groups with enough scored rows to show a stable rate. */
export const stabilityTiers = (r: StabilityRecord) =>
  Object.keys(TIER_LABEL).filter((t) => r.by_tier[t]?.stable != null)
