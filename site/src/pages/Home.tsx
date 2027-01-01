import { useEffect, useState, type MouseEvent } from 'react'
import { Link } from 'react-router-dom'
import { loadAccuracy, loadItems, type ItemSummary, type StabilityRecord } from '../data'
import { ItemTable, showStable } from '../components/ItemTable'
import { MoversList } from '../components/MoversList'
import { Showcase } from '../components/Showcase'
import { stabilityLine } from '../stability'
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
  const [record, setRecord] = useState<StabilityRecord | null>(null)
  const [opened, setOpened] = useState(0)
  const [error, setError] = useState(false)
  useEffect(() => {
    loadItems().then(setItems).catch(() => setError(true))
    loadAccuracy().then((a) => setRecord(a.stability ?? null)).catch(() => setRecord(null))
  }, [])
  const line = stabilityLine(record)
  const browseStable = (e: MouseEvent) => {
    showStable()
    setOpened((n) => n + 1)
    browse(e)
  }

  return (
    <section>
      <div className="hero">
        <div>
          <h1>{ratings ? 'Which skins look strongest this week?' : line ? 'Which skins will hold their price?' : "Where will this skin's price land?"}</h1>
          <p className="lede">
            {ratings
              ? 'Skins are rated against the market for the next 7 days. Each also has the range its price should fall in.'
              : line
                ? `${items ? items.length.toLocaleString('en-US') : 'The'} CS2 items worth $1 or more, rated each night for how steady their price should be over the next 3 days. ${line}`
                : `Forecast ranges 3 to 30 days out for ${items ? items.length.toLocaleString('en-US') : 'the'} CS2 items worth $1 or more, updated every night.`}
          </p>
          <p className="actions">
            {line && !ratings ? (
              <a className="cta" href="#browse" onClick={browseStable}>See stable skins</a>
            ) : (
              <a className="cta" href="#browse" onClick={browse}>Browse skins</a>
            )}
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
          <ItemTable key={opened} items={items} />
        </div>
      )}
    </section>
  )
}
