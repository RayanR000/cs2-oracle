import { useEffect, useState, type MouseEvent } from 'react'
import { Link } from 'react-router-dom'
import { loadItems, type ItemSummary } from '../data'
import { ItemTable } from '../components/ItemTable'
import { MoversList } from '../components/MoversList'
import { Showcase } from '../components/Showcase'
import { featured } from '../table'
import { useRatings } from '../useRatings'

// The router owns the hash, so scroll by hand instead of following the anchor.
const browse = (e: MouseEvent) => {
  e.preventDefault()
  document.getElementById('browse')?.scrollIntoView({ behavior: 'smooth' })
}

export function Home() {
  const ratings = useRatings()
  const [items, setItems] = useState<ItemSummary[] | null>(null)
  const [error, setError] = useState(false)
  useEffect(() => {
    loadItems().then(setItems).catch(() => setError(true))
  }, [])

  return (
    <section>
      <div className="hero">
        <div>
          <h1>{ratings ? 'Which skins look strongest this week?' : "Where will this skin's price land?"}</h1>
          <p className="lede">
            {ratings
              ? 'Skins are rated against the market for the next 7 days. Each also has the range its price should fall in.'
              : `Forecast ranges 3 to 30 days out for ${items ? items.length.toLocaleString('en-US') : 'the'} CS2 items worth $1 or more, updated every night.`}
          </p>
          <p className="actions">
            <a className="cta" href="#browse" onClick={browse}>Browse skins</a>
            <Link className="ghost" to="/accuracy">How accurate is it?</Link>
          </p>
        </div>
        <Showcase items={featured(items ?? [])} />
      </div>
      {ratings && <MoversList />}
      {error && <p className="muted">Could not load the item list. Try again later.</p>}
      {!items && !error && <p className="muted">Loading items…</p>}
      {items && (
        <div id="browse">
          <ItemTable items={items} />
        </div>
      )}
    </section>
  )
}
