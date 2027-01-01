import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { formatUsd, type ItemSummary } from '../data'
import { CATEGORIES, categoryOf, PRICE_TABS, tableRows, type Category, type SortKey } from '../table'
import { Star, useWatched } from '../watch'
import { Change, ItemName, rarity, Sparkline, Thumb } from './ItemBits'
import { StabilityBadge } from './StabilityBadge'

const PAGE = 30

type View = { cat: Category | 'Watchlist' | null; tab: number; key: SortKey; dir: 1 | -1; shown: number; stable: boolean }
// Kept outside the component so Back from an item returns to the same filters.
let saved: View = { cat: null, tab: 0, key: 'current_price', dir: -1, shown: PAGE, stable: false }

/** Opens the table on every stable skin; the caller remounts it. */
export const showStable = () => {
  saved = { ...saved, cat: null, tab: 0, stable: true, shown: PAGE }
}

export function ItemTable({ items }: { items: ItemSummary[] }) {
  const [view, setView] = useState(saved)
  const change = (next: Partial<View>) => setView((saved = { ...view, shown: PAGE, ...next }))
  const watched = useWatched()
  const navigate = useNavigate()
  const { cat, tab, key, dir, shown, stable } = view

  // Each category's picture is its most expensive item.
  const faces = useMemo(() => {
    const out = new Map<Category, ItemSummary>()
    for (const i of items) {
      const c = categoryOf(i.name)
      if (c && i.img && i.current_price > (out.get(c)?.current_price ?? 0)) out.set(c, i)
    }
    return out
  }, [items])
  const rows = useMemo(() => {
    const inCat =
      cat === 'Watchlist' ? items.filter((i) => watched.includes(i.id)) : cat ? items.filter((i) => categoryOf(i.name) === cat) : items
    return tableRows(inCat, tab, key, dir, stable)
  }, [items, watched, cat, tab, key, dir, stable])

  const head = (k: SortKey, label: string, className = 'num') => (
    <th className={className} aria-sort={key !== k ? undefined : dir > 0 ? 'ascending' : 'descending'}>
      <button type="button" onClick={() => change({ key: k, dir: key === k && dir < 0 ? 1 : -1 })}>
        {label}
        {key === k && (dir > 0 ? ' ↑' : ' ↓')}
      </button>
    </th>
  )

  return (
    <>
      <div className="cats" role="group" aria-label="Category">
        {CATEGORIES.filter((c) => faces.has(c)).map((c) => (
          <button key={c} type="button" aria-pressed={cat === c} onClick={() => change({ cat: cat === c ? null : c })}>
            <Thumb src={faces.get(c)!.img} />
            {c}
          </button>
        ))}
      </div>
      <div className="tabs">
        <div role="group" aria-label="Price">
          {PRICE_TABS.map((t, k) => (
            <button key={t} type="button" aria-pressed={k === tab} onClick={() => change({ tab: k })}>
              {t}
            </button>
          ))}
        </div>
        <button type="button" className="stable-tab" aria-pressed={stable} onClick={() => change({ stable: !stable })}>
          Stable only
        </button>
        <button type="button" aria-pressed={cat === 'Watchlist'} onClick={() => change({ cat: cat === 'Watchlist' ? null : 'Watchlist' })}>
          Watchlist{watched.length > 0 && ` (${watched.length})`}
        </button>
      </div>
      <table className="items">
        <thead>
          <tr>
            <th className="starcol" />
            <th>Item</th>
            {head('current_price', 'Price')}
            <th className="wide">Next 3 days</th>
            {head('c7', '7 days')}
            {head('c30', '30 days', 'num wide')}
            <th className="num wide">Last 30 days</th>
            <th className="num wide">Likely price in 7 days</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, shown).map((i) => (
            <tr key={i.id} style={rarity(i.color)} onClick={() => navigate(`/item/${i.id}`)}>
              <td className="starcol">
                <Star id={i.id} />
              </td>
              <td>
                <Link className="cell" to={`/item/${i.id}`} onClick={(e) => e.stopPropagation()}>
                  <Thumb src={i.img} color={i.color} />
                  <ItemName name={i.name} />
                </Link>
              </td>
              <td className="num">{formatUsd(i.current_price)}</td>
              <td className="wide">{i.stability ? <StabilityBadge label={i.stability} small /> : <span className="muted">—</span>}</td>
              <td className="num">
                <Change v={i.c7} />
              </td>
              <td className="num wide">
                <Change v={i.c30} />
              </td>
              <td className="num wide">
                <Sparkline values={i.spark} />
              </td>
              <td className="num wide">
                {i.range7 ? `${formatUsd(i.range7[0])} – ${formatUsd(i.range7[1])}` : <span className="muted">no forecast</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && (
        <p className="empty muted">
          {cat === 'Watchlist' && watched.length === 0
            ? 'Nothing here yet. Press the star beside an item to keep it in this browser.'
            : 'No items match these filters.'}
        </p>
      )}
      {rows.length > shown && (
        <button type="button" className="more" onClick={() => change({ shown: shown + PAGE })}>
          Show {Math.min(PAGE, rows.length - shown)} more
        </button>
      )}
    </>
  )
}
