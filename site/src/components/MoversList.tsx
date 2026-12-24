import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { formatUsd, loadMovers, loadPicks, TIER_LABEL, type ItemSummary, type Movers, type Picks } from '../data'
import { recordLine } from '../ratings'

function Column({ title, tone, rows }: { title: string; tone: string; rows: ItemSummary[] }) {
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
  const [tier, setTier] = useState('all')
  useEffect(() => {
    loadMovers().then(setMovers).catch(() => setMovers('missing'))
    loadPicks().then(setPicks).catch(() => setPicks(null))
  }, [])
  if (!movers) return null
  if (movers === 'missing') return <p className="note">Ratings were not updated last night. They return with the next update.</p>
  const { strongest, weakest } = movers[tier]
  const group = TIER_LABEL[Number(tier)]
  const tiers = ['all', ...Object.keys(movers).filter((k) => k !== 'all').sort()]
  return (
    <>
      <div className="filter" role="group" aria-label="Price">
        {tiers.map((k) => (
          <button key={k} type="button" aria-pressed={k === tier} onClick={() => setTier(k)}>
            {k === 'all' ? 'All prices' : TIER_LABEL[Number(k)]}
          </button>
        ))}
      </div>
      <div className={weakest ? 'columns' : undefined}>
        <Column title="Strongest" tone="up" rows={strongest} />
        {weakest && <Column title="Weakest" tone="down" rows={weakest} />}
      </div>
      <p className="note">
        {group
          ? `Ranked only against other ${group} skins, so an item's own rating, which compares it with every skin, can differ. `
          : 'Ratings compare skins with each other over the next 7 days. '}
        {!weakest && `There is no weakest list here because our weak picks at ${group} have not reliably lagged. `}
        When the whole market falls, a strong skin can still lose value. {picks && recordLine(picks, tier)} <Link to="/accuracy">{group ? 'See past picks across all prices →' : 'See every past pick →'}</Link>
      </p>
    </>
  )
}
