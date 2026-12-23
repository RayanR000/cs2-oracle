import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { formatDate, formatUsd, loadAccuracy, loadItem, TIER_LABEL, type Accuracy, type ItemDetail } from '../data'
import { accuracyLine, rangeRows } from '../rows'

export function Item() {
  const id = Number(useParams().id)
  const [item, setItem] = useState<ItemDetail | null | 'missing'>(null)
  const [acc, setAcc] = useState<Accuracy | null>(null)
  useEffect(() => {
    setItem(null)
    if (!Number.isInteger(id)) return setItem('missing')
    loadItem(id).then(setItem).catch(() => setItem('missing'))
    loadAccuracy().then(setAcc).catch(() => setAcc(null))
  }, [id])

  if (item === 'missing')
    return (
      <section>
        <h1>Item not found</h1>
        <p className="muted">It may be under $1 or no longer forecast. <Link to="/">Back to search</Link></p>
      </section>
    )
  if (!item) return <p className="muted">Loading…</p>

  return (
    <section>
      <h1>{item.name}</h1>
      <p className="lede">
        <span className="price">{formatUsd(item.current_price)}</span> · {TIER_LABEL[item.tier]} · as of {formatDate(item.forecast_date)}
      </p>
      <table className="ranges">
        <thead>
          <tr>
            <th>In</th>
            <th className="num">Low</th>
            <th className="num">High</th>
            <th className="num">95% range</th>
          </tr>
        </thead>
        <tbody>
          {rangeRows(item).map((r) => (
            <tr key={r.horizon}>
              <td>{r.label}</td>
              {r.low === null ? (
                <td className="muted num" colSpan={3}>no forecast</td>
              ) : (
                <>
                  <td className="num">{r.low}</td>
                  <td className="num">{r.high}</td>
                  <td className="num muted">{r.wide ?? '—'}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="note">
        Low to high is where the price should land 8 times in 10; the wider 95% range, 19 times in 20. Neither
        is a buy or sell call.
        {acc && <><br />{accuracyLine(acc, item.tier, 3)}. <Link to="/accuracy">Full record →</Link></>}
      </p>
    </section>
  )
}
