import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { formatUsd, loadItems, TIER_LABEL, type ItemSummary } from '../data'
import { MoversList } from '../components/MoversList'
import { searchItems } from '../search'
import { useRatings } from '../useRatings'

export function Home() {
  const ratings = useRatings()
  const [items, setItems] = useState<ItemSummary[] | null>(null)
  const [error, setError] = useState(false)
  const [q, setQ] = useState('')
  useEffect(() => {
    loadItems().then(setItems).catch(() => setError(true))
  }, [])
  const results = useMemo(() => (items ? searchItems(items, q) : []), [items, q])

  return (
    <section className="home">
      <h1>{ratings ? 'Which skins look strongest this week?' : "Where will this skin's price land?"}</h1>
      <p className="lede">
        {ratings
          ? 'Skins are rated against the market for the next 7 days. Search one to see its rating and the range its price should fall in.'
          : 'Search an item to see the range its price should fall in over the next 3, 7, 14 and 30 days, and how often our past ranges were right.'}
      </p>
      <input
        className="search"
        autoFocus
        placeholder={items ? `Search ${items.length.toLocaleString()} items, e.g. "redline field-tested"` : 'Loading items…'}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        disabled={!items}
        aria-label="Search items"
      />
      {error && <p className="muted">Could not load the item list. Try again later.</p>}
      {q.trim() && items && results.length === 0 && <p className="muted">No items match “{q}”.</p>}
      <ul className="results">
        {results.map((it) => (
          <li key={it.id}>
            <Link to={`/item/${it.id}`}>
              <span className="name">{it.name}</span>
              <span className="muted">{TIER_LABEL[it.tier]}</span>
              <span className="price">{formatUsd(it.current_price)}</span>
            </Link>
          </li>
        ))}
      </ul>
      {ratings && !q.trim() && <MoversList />}
      {!q.trim() && (
        <p className="muted small">
          Only items worth $1 or more are covered. <Link to="/accuracy">See how accurate the ranges have been →</Link>
        </p>
      )}
    </section>
  )
}
