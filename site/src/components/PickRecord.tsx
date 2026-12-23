import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { formatDate, formatUsd, loadPicks, type Pick, type Picks } from '../data'
import { recordLine, signedPct, tone } from '../ratings'

const Move = ({ v }: { v: number }) => <td className={`num ${tone(v)}`}>{signedPct(v)}</td>

function PickTable({ title, picks, market }: { title: string; picks: Pick[]; market: number }) {
  return (
    <div>
      <h3>{title}</h3>
      <table className="ranges picks">
        <thead>
          <tr>
            <th>Item</th>
            <th className="num">Price</th>
            <th className="num">7-day move</th>
            <th className="num">vs market</th>
          </tr>
        </thead>
        <tbody>
          {picks.map((p) => (
            <tr key={p.name}>
              <td>{p.id ? <Link to={`/item/${p.id}`}>{p.name}</Link> : p.name}</td>
              <td className="num">{formatUsd(p.price)}</td>
              <Move v={p.move} />
              <Move v={p.move - market} />
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function PickRecord() {
  const [data, setData] = useState<Picks | null>(null)
  const [error, setError] = useState(false)
  const [date, setDate] = useState<string | null>(null)
  useEffect(() => {
    loadPicks().then(setData).catch(() => setError(true))
  }, [])
  if (error) return <p className="muted">Could not load the pick record.</p>
  if (!data) return <p className="muted">Loading…</p>
  const s = data.summary
  const day = data.days.find((d) => d.date === date) ?? data.days[0]

  return (
    <>
      <h2>Did the ratings pick winners?</h2>
      <p className="lede">{recordLine(data)}</p>
      {s && (
        <table className="ranges">
          <thead>
            <tr>
              <th>Typical 7-day move</th>
              <th className="num">Strong</th>
              <th className="num">Market</th>
              <th className="num">Weak</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Average of {s.n_days} {s.n_days === 1 ? 'day' : 'days'}</td>
              <Move v={s.top} />
              <Move v={s.market} />
              <Move v={s.bottom} />
            </tr>
          </tbody>
        </table>
      )}
      <p className="note">
        {s && <>Strong picks did better than weak ones on {s.days_won} of {s.n_days} days. </>}
        Each move starts the day after the rating was made, so a reader could have acted on it. Prices are asking
        prices before fees, and the 7-day periods overlap, so the days are not independent. Picks are saved before
        their result is known and never changed.
      </p>
      {day && (
        <>
          <div className="daybar">
            <h2>Every pick</h2>
            <select aria-label="Rating date" value={day.date} onChange={(e) => setDate(e.target.value)}>
              {data.days.map((d) => (
                <option key={d.date} value={d.date}>
                  {formatDate(d.date)}: {Math.round(d.beat * 100)}% beat the market
                </option>
              ))}
            </select>
          </div>
          <p className="muted small">The market moved {signedPct(day.market)} over these 7 days.</p>
          <PickTable title="Rated strong" picks={day.strong} market={day.market} />
          <PickTable title="Rated weak" picks={day.weak} market={day.market} />
        </>
      )}
    </>
  )
}
