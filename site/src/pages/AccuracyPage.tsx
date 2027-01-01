import { useEffect, useMemo, useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { formatDate, HORIZONS, loadAccuracy, TIER_LABEL, type Accuracy } from '../data'
import { PickRecord } from '../components/PickRecord'
import { StabilityRecord } from '../components/StabilityRecord'
import { newReleaseLine, windowLabel } from '../rows'
import { useRatings } from '../useRatings'

const COLORS: Record<number, string> = { 3: '#8fb3ff', 7: '#b8a3f5', 14: '#7fd1c1', 30: '#e8c27a' }
const pct = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`)

export function AccuracyPage() {
  const ratings = useRatings()
  const [acc, setAcc] = useState<Accuracy | null>(null)
  const [error, setError] = useState(false)
  useEffect(() => {
    loadAccuracy().then(setAcc).catch(() => setError(true))
  }, [])
  const series = useMemo(() => {
    if (!acc) return []
    const byWeek = new Map<string, Record<string, number | string>>()
    for (const p of acc.weekly) {
      const row = byWeek.get(p.week) ?? { week: p.week }
      row[`h${String(p.horizon).padStart(2, '0')}`] = Math.round(p.hit_rate * 1000) / 10
      byWeek.set(p.week, row)
    }
    return [...byWeek.values()].sort((a, b) => String(a.week).localeCompare(String(b.week)))
  }, [acc])

  if (error) return <p className="muted">Could not load the accuracy record.</p>
  if (!acc) return <p className="muted">Loading…</p>
  const tiers = Object.keys(TIER_LABEL).map(Number)

  return (
    <section>
      {ratings && (
        <>
          <h1>Track record</h1>
          <PickRecord />
        </>
      )}
      {acc.stability && (
        <>
          {ratings ? <h2>Did stable skins hold their price?</h2> : <h1>Did stable skins hold their price?</h1>}
          <StabilityRecord rec={acc.stability} />
        </>
      )}
      {ratings || acc.stability ? <h2>How often were the ranges right?</h2> : <h1>How often were the ranges right?</h1>}
      <p className="lede">
        Every range aims to contain the real price 80% of the time. This is the measured share that did, on items
        worth $1 or more, over the last {acc.window_dates} scored days. Bad weeks stay in.
      </p>
      <table className="ranges">
        <thead>
          <tr>
            <th>Price group</th>
            {HORIZONS.map((h) => <th key={h} className="num">{h} days</th>)}
          </tr>
        </thead>
        <tbody>
          {tiers.map((t) => (
            <tr key={t}>
              <td>{TIER_LABEL[t]}</td>
              {HORIZONS.map((h) => <td key={h} className="num">{pct(acc.by_tier[String(h)]?.[String(t)])}</td>)}
            </tr>
          ))}
          <tr className="windows">
            <td>Scored dates</td>
            {HORIZONS.map((h) => <td key={h} className="num">{windowLabel(acc, h) ?? '—'}</td>)}
          </tr>
        </tbody>
      </table>
      {acc.new_releases && (
        <p className="note">
          New releases are scored apart and are not in this table. {newReleaseLine(acc)}.
        </p>
      )}
      {acc.by_tier_95 && (
        <>
          <h2>The wider 95% range</h2>
          <p className="note">
            Each item also shows a wider range that aims to contain the price 95% of the time. It is the 80% range
            widened by a factor fitted only on forecasts whose outcome was already known on that date. It was first
            published on {acc.wide ? formatDate(acc.wide.live_from) : 'late December 2026'}; the rates below for earlier
            dates replay the same rule on past forecasts.
          </p>
          <table className="ranges">
            <thead>
              <tr>
                <th>Price group</th>
                {HORIZONS.map((h) => <th key={h} className="num">{h} days</th>)}
              </tr>
            </thead>
            <tbody>
              {tiers.map((t) => (
                <tr key={t}>
                  <td>{TIER_LABEL[t]}</td>
                  {HORIZONS.map((h) => <td key={h} className="num">{pct(acc.by_tier_95?.[String(h)]?.[String(t)])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      <p className="note">
        — means not enough scored forecasts yet to give an honest number. Each column covers its own most recent
        scored dates (a longer horizon is scored later), so the columns are not the same weeks.
      </p>
      <p className="note">
        Hit rates fall when the whole market becomes more volatile at once. The ranges are refit nightly on recent
        results, so the correction lags by about a week. A per-price-group correction went live on 16 Dec 2026.
      </p>
      <p className="note">
        Late December 2026: prices now ignore a marketplace's quotes when its whole feed has stopped updating (8 or more
        days with almost nothing changed). Some feeds had been frozen for months, which made prices look calmer than
        they were. Forecasts scored before the change
        were scored on the old prices and are shown unchanged.
      </p>
      <h2>Week by week</h2>
      {series.length === 0 ? (
        <p className="muted">Not enough scored weeks yet.</p>
      ) : (
        <div className="chart panel">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={series} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
              <CartesianGrid stroke="#272d3b" vertical={false} />
              <XAxis dataKey="week" stroke="#98a1b5" fontSize={12} />
              <YAxis domain={[(min: number) => Math.max(0, Math.floor((min - 5) / 10) * 10), 100]} allowDecimals={false} tickFormatter={(v: number) => `${v}%`} stroke="#98a1b5" fontSize={12} />
              <Tooltip formatter={(v) => `${v}%`} contentStyle={{ background: '#202532', border: '1px solid #272d3b' }} />
              <Legend itemSorter="dataKey" />
              <ReferenceLine y={80} stroke="#98a1b5" strokeDasharray="4 4" label={{ value: 'target 80%', fill: '#98a1b5', fontSize: 12, position: 'insideTopRight' }} />
              {HORIZONS.map((h) => (
                <Line key={h} type="monotone" dataKey={`h${String(h).padStart(2, '0')}`} name={`${h} days`} stroke={COLORS[h]} dot={false} strokeWidth={2} connectNulls isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  )
}
