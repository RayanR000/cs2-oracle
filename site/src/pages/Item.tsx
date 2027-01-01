import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { formatDate, formatUsd, loadAccuracy, loadItem, loadItems, TIER_LABEL, type Accuracy, type ItemDetail, type ItemSummary } from '../data'
import { Change, ItemName, rarity, Thumb } from '../components/ItemBits'
import { PriceChart } from '../components/PriceChart'
import { RatingBadge } from '../components/RatingBadge'
import { StabilityBadge } from '../components/StabilityBadge'
import { stabilityLine, stabilityMeaning } from '../stability'
import { ratingLine } from '../ratings'
import { accuracyLine, newReleaseLine, rangeRows } from '../rows'
import { splitName, variantsOf } from '../table'
import { useRatings } from '../useRatings'
import { Star } from '../watch'

export function Item() {
  const ratings = useRatings()
  const id = Number(useParams().id)
  const [item, setItem] = useState<ItemDetail | null | 'missing'>(null)
  const [acc, setAcc] = useState<Accuracy | null>(null)
  const [items, setItems] = useState<ItemSummary[]>([])
  useEffect(() => {
    loadItems().then(setItems).catch(() => setItems([]))
  }, [])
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

  const [title, sub] = splitName(item.name)
  const variants = variantsOf(items, item.name)
  const seen = (item.history ?? []).filter((v): v is number => v != null)
  const low = Math.min(item.current_price, ...seen)
  const high = Math.max(item.current_price, ...seen)
  const [weapon] = sub.split(' · ')
  const more = items
    .filter((i) => i.id !== item.id && i.range7 && splitName(i.name)[1].split(' · ')[0] === weapon && !variants.some((v) => v.item.id === i.id))
    .sort((a, b) => b.current_price - a.current_price)
    .slice(0, 4)

  return (
    <section className="detail">
      <aside>
        <div className="stage" style={rarity(item.color)}>
          <Thumb src={item.img} className="art" />
        </div>
        <h1>{title}</h1>
        <p className="muted">{[sub, `${TIER_LABEL[item.tier]} group`].filter(Boolean).join(' · ')}</p>
        <p className="quote">
          <span className="price big">{formatUsd(item.current_price)}</span>
          <span><Change v={item.c7} /> <span className="muted">7 days</span></span>
          <span><Change v={item.c30} /> <span className="muted">30 days</span></span>
        </p>
        <p className="muted small">As of {formatDate(item.forecast_date)}</p>
        {seen.length > 1 && high > low && (
          <div className="meter">
            <div className="track"><i style={{ left: `${((item.current_price - low) / (high - low)) * 100}%` }} /></div>
            <div className="ends">
              <span>{formatUsd(low)}</span>
              <span className="muted">90-day range</span>
              <span>{formatUsd(high)}</span>
            </div>
          </div>
        )}
        <Star id={item.id} label />
        {variants.length > 1 && (
          <nav className="variants" aria-label="Other versions">
            {variants.map((v) => (
              <Link key={v.item.id} to={`/item/${v.item.id}`} aria-current={v.item.id === item.id ? 'page' : undefined}>
                <span>{v.label}</span>
                <span className="price">{formatUsd(v.item.current_price)}</span>
              </Link>
            ))}
          </nav>
        )}
      </aside>
      <div className="main-col">
      {item.rating && (
        <div className="rating">
          <RatingBadge label={item.rating.label} />
          <p>
            {ratingLine(item.rating)}{' '}
            <span className="muted">In a falling market, a strong skin can still lose value.</span>
          </p>
        </div>
      )}
      {ratings && !item.rating && <p className="note">Not rated today: too few marketplaces quoted it, or it has no 7-day forecast.</p>}
      {item.stability && (
        <div className="rating">
          <StabilityBadge label={item.stability} />
          <p>
            {stabilityMeaning(item.stability)}{' '}
            <span className="muted">
              {stabilityLine(acc?.stability, item.stability)} <Link to="/accuracy">Full record →</Link>
            </span>
          </p>
        </div>
      )}
      <PriceChart key={item.id} item={item} />
      <div className="under">
        <table className="ranges">
          <thead>
            <tr>
              <th>In</th>
              <th className="num">Low</th>
              <th className="num">High</th>
              <th className="num wide">95% range</th>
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
                    <td className="num muted wide">{r.wide ?? '—'}</td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        <div className="panel">
          <h2>How far to trust this</h2>
          {item.new_release && (
            <p className="caution">
              New release. This range was tuned on older items, so it can miss more often here. New releases only get a
              3-day forecast.
            </p>
          )}
          <p className="muted">
            Low to high {item.new_release ? 'aims to hold the price' : 'is where the price should land'} 8 times in 10;
            the wider 95% range, 19 times in 20. Neither is a buy or sell call.
          </p>
          {acc && (
            <p className="muted">
              {item.new_release ? newReleaseLine(acc) : accuracyLine(acc, item.tier, 7)}. <Link to="/accuracy">Full record →</Link>
            </p>
          )}
        </div>
      </div>
      {more.length > 0 && (
        <>
          <h2>More {weapon} items</h2>
          <div className="cards">
            {more.map((i) => (
              <Link key={i.id} to={`/item/${i.id}`} style={rarity(i.color)}>
                <Thumb src={i.img} color={i.color} />
                <ItemName name={i.name} />
                <span className="price">{formatUsd(i.current_price)} <Change v={i.c7} /></span>
              </Link>
            ))}
          </div>
        </>
      )}
      </div>
    </section>
  )
}
