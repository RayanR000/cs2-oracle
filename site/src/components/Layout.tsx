import { Link, Outlet } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { formatDate, loadMeta, type Meta } from '../data'
import { StaleBanner } from './StaleBanner'

export function Layout() {
  const [meta, setMeta] = useState<Meta | null>(null)
  useEffect(() => {
    loadMeta().then(setMeta).catch(() => setMeta(null))
  }, [])
  return (
    <div className="shell">
      <header className="top">
        <Link to="/" className="brand">CS2 Oracle</Link>
        <nav>
          <Link to="/accuracy">Accuracy</Link>
        </nav>
        {meta && <span className="asof">Prices as of {formatDate(meta.forecast_date)}</span>}
      </header>
      {meta && <StaleBanner forecastDate={meta.forecast_date} />}
      <main>
        <Outlet context={meta?.ratings === true} />
      </main>
      <footer>
        {meta?.ratings ? 'Ratings and price' : 'Price'} ranges for CS2 items, updated once a day. A{' '}
        {meta?.ratings ? 'rating or range' : 'range'} is not a buy or sell call.{' '}
        <a href="https://github.com/RayanR000/cs2-oracle">Source</a>
      </footer>
    </div>
  )
}
