import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { formatDate, TIER_LABEL, type StabilityRates, type StabilityRecord as Rec } from '../data'
import { stabilityTiers } from '../stability'

const pct = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`)
const COLUMNS: [keyof StabilityRates, string][] = [['stable', 'Stable'], ['typical', 'Typical'], ['jumpy', 'Jumpy'], ['all', 'All skins']]
const LINES: [keyof StabilityRates, string, string][] = [['stable', 'Stable', '#8fb3ff'], ['all', 'All skins', '#98a1b5'], ['jumpy', 'Jumpy', '#e8c27a']]

/** How often each stability label held its price: the whole record, bad days included. */
export function StabilityRecord({ rec }: { rec: Rec }) {
  const rows: [string, StabilityRates][] = [
    ['All prices', rec.rates],
    ...stabilityTiers(rec).map((t): [string, StabilityRates] => [TIER_LABEL[Number(t)], rec.by_tier[t]]),
  ]
  const series = rec.weekly.map((w) => ({
    week: w.week,
    ...Object.fromEntries(LINES.map(([k]) => [k, w[k] == null ? null : Math.round(w[k] * 1000) / 10])),
  }))
  return (
    <>
      <p className="lede">
        Every night each skin is rated stable, typical or jumpy for the next {rec.horizon} days. This is the share whose
        price was still within {pct(rec.limit)} when the {rec.horizon} days were up, over the last {rec.n_dates} scored days.
      </p>
      <table className="ranges">
        <thead>
          <tr>
            <th>Price group</th>
            {COLUMNS.map(([k, name]) => <th key={k} className="num">{name}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, r]) => (
            <tr key={name}>
              <td>{name}</td>
              {COLUMNS.map(([k]) => <td key={k} className="num">{pct(r[k])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="note">
        Forecasts from {formatDate(rec.start)} to {formatDate(rec.end)}.{' '}
        {rec.worst_day && `On the worst of those days, ${formatDate(rec.worst_day.date)}, ${pct(rec.worst_day.rate)} of stable skins held. `}
        Most skins move little in {rec.horizon} days, so compare Stable with All skins.
      </p>
      {rec.start < rec.live_from && (
        <p className="note">
          The labels were first published in January 2027. Days before that apply the same rule to scores the forecast had
          already stored each night, and the rule was chosen after seeing them. A test with its pass mark fixed in advance
          runs on the first 20 scored days from {formatDate(rec.live_from)}.
        </p>
      )}
      {series.length > 1 && (
        <div className="chart panel">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={series} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
              <CartesianGrid stroke="#272d3b" vertical={false} />
              <XAxis dataKey="week" stroke="#98a1b5" fontSize={12} />
              <YAxis domain={[(min: number) => Math.max(0, Math.floor((min - 5) / 10) * 10), 100]} allowDecimals={false} tickFormatter={(v: number) => `${v}%`} stroke="#98a1b5" fontSize={12} />
              <Tooltip formatter={(v) => `${v}%`} contentStyle={{ background: '#202532', border: '1px solid #272d3b' }} />
              <Legend itemSorter={null} />
              {LINES.map(([k, name, color]) => (
                <Line key={k} type="monotone" dataKey={k} name={name} stroke={color} dot={false} strokeWidth={2} connectNulls isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </>
  )
}
