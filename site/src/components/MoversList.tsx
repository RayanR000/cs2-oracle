import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { formatUsd, loadMovers, loadPicks, type Mover, type Movers, type Picks } from '../data'
import { recordLine } from '../ratings'

function Column({ title, tone, rows }: { title: string; tone: string; rows: Mover[] }) {
  return (
    <div>
      <h2 className={tone}>{title}</h2>
      <ol className="movers">
        {rows.map((m) => (
          <li key={m.id}>
            <Link to={`/item/${m.id}`}>
              <span className="name">{m.name}</span>
              <span className="price">{formatUsd(m.current_price)}</span>
            </Link>
          </li>
        ))}
      </ol>
    </div>
  )
}

export function MoversList() {
  const [movers, setMovers] = useState<Movers | null | 'missing'>(null)
  const [picks, setPicks] = useState<Picks | null>(null)
  useEffect(() => {
    loadMovers().then(setMovers).catch(() => setMovers('missing'))
    loadPicks().then(setPicks).catch(() => setPicks(null))
  }, [])
  if (!movers) return null
  if (movers === 'missing') return <p className="note">Ratings were not updated last night. They return with the next update.</p>
  return (
    <>
      <div className="columns">
        <Column title="Strongest" tone="up" rows={movers.strongest} />
        <Column title="Weakest" tone="down" rows={movers.weakest} />
      </div>
      <p className="note">
        Ratings compare skins with each other over the next 7 days. When the whole market falls, a strong skin can
        still lose value. {picks && recordLine(picks)} <Link to="/accuracy">See every past pick →</Link>
      </p>
    </>
  )
}
