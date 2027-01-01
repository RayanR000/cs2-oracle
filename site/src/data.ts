/** `ratings` is only present once ratings are public; every rating element on the site hangs off it. */
export type Meta = { forecast_date: string; generated_at: string; n_items: number; ratings?: boolean }
/** How steady an item's price should be over the next 3 days, against the day's other items. */
export type Stability = 'stable' | 'typical' | 'jumpy'
export type StabilityRates = Record<Stability | 'all', number | null>
export type StabilityRecord = {
  horizon: number
  limit: number
  n_dates: number
  start: string
  end: string
  live_from: string
  rates: StabilityRates
  worst_day: { date: string; rate: number } | null
  by_tier: Record<string, StabilityRates>
  weekly: (StabilityRates & { week: string })[]
}
export type RatingLabel = 'strong' | 'above' | 'average' | 'below' | 'weak'
export type Rating = { label: RatingLabel; place: number; of: number }
export type MoverLists = { strongest: ItemSummary[]; weakest?: ItemSummary[] }
/** Keyed "all" or by price tier. A tier has no `weakest` when its weak picks have not proven out. */
export type Movers = { all: MoverLists } & Record<string, MoverLists>
export type Pick = { id: number | null; name: string; price: number; move: number }
export type PickFigures = { beat: number; top: number; market: number; bottom: number }
export type PickDay = PickFigures & { date: string; strong: Pick[]; weak: Pick[] }
export type Picks = { days: PickDay[]; summary: (PickFigures & { n_days: number; days_won: number }) | null; groups: Record<string, { n_days: number; beat: number }> }
/** The optional fields feed the home table; rating lists carry only the first four. */
export type ItemSummary = {
  id: number
  name: string
  tier: number
  current_price: number
  img?: string | null
  /** The item's in-game rarity colour. */
  color?: string | null
  c7?: number | null
  c30?: number | null
  range7?: [number, number] | null
  spark?: (number | null)[]
  stability?: Stability | null
}
export type Range = { low: number; high: number; low95?: number; high95?: number }
export type ItemDetail = ItemSummary & { forecast_date: string; ranges: Record<string, Range>; history?: (number | null)[]; rating?: Rating; new_release?: boolean }
export type WeeklyPoint = { week: string; horizon: number; hit_rate: number }
/** New releases are not in the price-group tables; this is their own 3-day record. */
export type NewReleaseRecord = {
  horizon: number
  start: string
  end: string
  hit_rate: number | null
  hit_rate_95: number | null
  recent_dates: number
  recent_hit_rate: number | null
}
export type Accuracy = {
  window_dates: number
  windows?: Record<string, { start: string; end: string } | null>
  by_tier: Record<string, Record<string, number | null>>
  by_tier_95?: Record<string, Record<string, number | null>>
  wide?: { nominal: number; live_from: string }
  weekly: WeeklyPoint[]
  new_releases?: NewReleaseRecord | null
  stability?: StabilityRecord | null
}

export const HORIZONS = [3, 7, 14, 30] as const

export const TIER_LABEL: Record<number, string> = {
  1: '$1–5',
  2: '$5–20',
  3: '$20–100',
  4: '$100–1,000',
  5: '$1,000+',
}

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`./data/${path}`)
  if (!res.ok) throw new Error(`${path}: ${res.status}`)
  return (await res.json()) as T
}

export const loadMeta = () => getJson<Meta>('meta.json')
let itemList: Promise<ItemSummary[]> | null = null
/** Shared by search, the home table and the item page; a failed load is retried next time. */
export const loadItems = () =>
  (itemList ??= getJson<ItemSummary[]>('items.json').catch((e) => {
    itemList = null
    throw e
  }))
export const loadItem = (id: number) => getJson<ItemDetail>(`item/${id}.json`)
export const loadAccuracy = () => getJson<Accuracy>('accuracy.json')
export const loadMovers = () => getJson<Movers>('movers.json')
export const loadPicks = () => getJson<Picks>('picks.json')

/** Whole days between a YYYY-MM-DD forecast date and the viewer's local today. */
export function staleDays(forecastDate: string, today: Date): number {
  const [y, m, d] = forecastDate.split('-').map(Number)
  const fd = Date.UTC(y, m - 1, d)
  const td = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate())
  return Math.round((td - fd) / 86_400_000)
}

const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
export const formatUsd = (n: number) => usd.format(n)

export function formatDate(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
}
