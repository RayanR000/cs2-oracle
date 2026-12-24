import { TIER_LABEL, type Picks, type Rating, type RatingLabel } from './data'

export const RATING_NAME: Record<RatingLabel, string> = {
  strong: 'Strong',
  above: 'Above average',
  average: 'Average',
  below: 'Below average',
  weak: 'Weak',
}

const MEANING: Record<RatingLabel, string> = {
  strong: 'Among the skins most likely to beat the market over the next 7 days',
  above: 'More likely than most to beat the market over the next 7 days',
  average: 'Expected to move roughly with the market over the next 7 days',
  below: 'More likely than most to lag the market over the next 7 days',
  weak: 'Among the skins most likely to lag the market over the next 7 days',
}

/** The rating in words, with its place. It is relative, so it never says the price will rise or fall. */
export const ratingLine = (r: Rating) =>
  `${MEANING[r.label]}. Ranked ${r.place.toLocaleString('en-US')} of ${r.of.toLocaleString('en-US')}.`

/** A signed percentage with a true minus sign; anything that rounds to zero has no sign. */
export function signedPct(v: number, digits = 1): string {
  const n = Math.abs(v * 100).toFixed(digits)
  if (Number(n) === 0) return `${n}%`
  return `${v > 0 ? '+' : '−'}${n}%`
}

export const tone = (v: number) => (Number((Math.abs(v) * 100).toFixed(1)) === 0 ? 'muted' : v > 0 ? 'up' : 'down')

/** One sentence on how past strong picks did, good or bad, or why there is no number yet. *tier* is a price group. */
export function recordLine(p: Picks, tier = 'all'): string {
  const s = tier === 'all' ? p.summary : p.groups[tier]
  if (!s) return 'No picks have finished their 7 days yet.'
  const group = TIER_LABEL[Number(tier)]
  const result = group ? `of the strongest ${group} skins beat the typical ${group} skin` : 'of strong picks beat the market'
  return `Over the last ${s.n_days} finished ${s.n_days === 1 ? 'day' : 'days'}, ${Math.round(s.beat * 100)}% ${result} (50% would be a coin flip).`
}
