import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { formatDate, loadMeta, type Meta } from '../data'
import { Search } from './Search'
import { StaleBanner } from './StaleBanner'

export function Layout() {
  const [meta, setMeta] = useState<Meta | null>(null)
  const { pathname } = useLocation()
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [pathname])
  useEffect(() => {
    loadMeta().then(setMeta).catch(() => setMeta(null))
  }, [])
  return (
    <div className="page">
      <header className="top">
        <div className="shell">
          <Link to="/" className="brand">
            <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true">
              <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeWidth="2.4" />
              <path d="M12 1v7M12 16v7M1 12h7M16 12h7" stroke="currentColor" strokeWidth="2.4" />
              <circle cx="12" cy="12" r="2.2" fill="currentColor" />
            </svg>
            <span>CS2 <em>Oracle</em></span>
          </Link>
          <Search />
          <nav>
            <NavLink to="/accuracy">Accuracy</NavLink>
          </nav>
          {meta && <span className="asof">Prices as of {formatDate(meta.forecast_date)}</span>}
        </div>
      </header>
      <main className="shell">
        {meta && <StaleBanner forecastDate={meta.forecast_date} />}
        <Outlet context={meta?.ratings === true} />
      </main>
      <footer className="shell">
        {meta?.ratings ? 'Ratings, stability and price' : 'Stability ratings and price'} ranges for CS2 items, updated once a day. A{' '}
        {meta?.ratings ? 'rating or range' : 'stability rating or range'} is not a buy or sell call.{' '}
        Item pictures from the community <a href="https://github.com/ByMykel/CSGO-API">CSGO-API</a>.{' '}
        <a href="https://github.com/RayanR000/cs2-oracle">Source</a>
      </footer>
    </div>
  )
}
