import { useEffect, useRef, useState, type PointerEvent } from 'react'
import { formatUsd, HORIZONS, type ItemDetail } from '../data'

const BACK = [30, 90]
const AHEAD = [7, 14, 30]

function Spans({ label, options, value, text, pick }: { label: string; options: number[]; value: number; text: (d: number) => string; pick: (d: number) => void }) {
  return (
    <span className="spans" role="group" aria-label={label}>
      {options.map((d) => (
        <button key={d} type="button" aria-pressed={d === value} onClick={() => pick(d)}>
          {text(d)}
        </button>
      ))}
    </span>
  )
}

/** Past price on the left of "today", the 80% range fanning out to the right. The table has the 95% range. */
export function PriceChart({ item }: { item: ItemDetail }) {
  const box = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  const [at, setAt] = useState<number | null>(null)
  const [ahead, setAhead] = useState(14)
  const [span, setSpan] = useState(90)
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    ro.observe(box.current!)
    return () => ro.disconnect()
  }, [])

  const past = item.history ?? []
  const back = Math.max(Math.min(span, past.length) - 1, 1)
  const hist = past.slice(-back - 1).flatMap((v, k) => (v == null ? [] : [[k - back, v] as const]))
  // [day, low, high]; the fan opens from today's quoted price.
  const p = item.current_price
  const fan = [
    [0, p, p],
    ...HORIZONS.filter((h) => h <= ahead).flatMap((h) => {
      const r = item.ranges[String(h)]
      return r ? [[h, r.low, r.high]] : []
    }),
  ]
  const narrow = width < 560
  const H = narrow ? 280 : 420
  const L = 4
  const R = narrow ? 62 : 74
  const T = 12
  const B = 26
  const all = [p, ...hist.map(([, v]) => v), ...fan.flatMap((f) => f.slice(1))]
  const min = Math.min(...all)
  const max = Math.max(...all)
  const pad = (max - min) * 0.08 || 1
  const lo = Math.max(0, min - pad)
  const hi = max + pad
  const x = (d: number) => L + ((d + back) / (back + ahead)) * (width - L - R)
  const y = (v: number) => T + ((hi - v) / (hi - lo)) * (H - T - B)
  const band = [...fan.map((f) => [x(f[0]), y(f[2])]), ...fan.map((f) => [x(f[0]), y(f[1])]).reverse()].join(' ')
  const line = hist.map(([d, v]) => `${x(d)},${y(v)}`).join(' ')
  const money = (v: number) => (v >= 1000 ? `$${Math.round(v).toLocaleString('en-US')}` : `$${v.toFixed(2)}`)

  const day = (offset: number) => {
    const [yy, mm, dd] = item.forecast_date.split('-').map(Number)
    return new Date(Date.UTC(yy, mm - 1, dd + offset)).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
  }
  const points = [...hist.filter(([d]) => d < 0).map(([d]) => d), ...fan.map((f) => f[0])]
  const nearest = (e: PointerEvent<SVGSVGElement>) => {
    const d = ((e.clientX - e.currentTarget.getBoundingClientRect().left - L) / (width - L - R)) * (back + ahead) - back
    setAt(points.reduce((a, b) => (Math.abs(b - d) < Math.abs(a - d) ? b : a)))
  }
  // The hovered point: a price in the past, the two ends of the range ahead.
  const hover = (() => {
    if (at == null || !points.includes(at)) return null
    if (at > 0) {
      const f = fan.find((q) => q[0] === at)!
      return { title: `In ${at} days, ${day(at)}`, value: `${formatUsd(f[1])} – ${formatUsd(f[2])}`, dots: [f[1], f[2]] }
    }
    const v = at === 0 ? p : hist.find(([d]) => d === at)![1]
    return { title: at === 0 ? 'Today' : day(at), value: formatUsd(v), dots: [v] }
  })()
  const week = item.ranges['7']

  return (
    <figure className="chart-panel">
      <div className="controls">
        <Spans label="History" options={BACK} value={span} text={(d) => (d === 30 ? '1 month' : '3 months')} pick={setSpan} />
        <Spans label="Days ahead" options={AHEAD} value={ahead} text={(d) => `${d} days ahead`} pick={setAhead} />
      </div>
      <div ref={box} className="plot">
        {hover && (
          <div className="tip" style={x(at!) > width / 2 ? { right: width - x(at!) + 12 } : { left: x(at!) + 12 }}>
            <span>{hover.title}</span>
            <b>{hover.value}</b>
          </div>
        )}
        {width > 0 && (
          <svg
            width={width}
            height={H}
            role="img"
            aria-label={`Price of ${item.name} over the past ${back + 1} days, and forecast ranges for the next ${ahead}`}
            onPointerMove={nearest}
            onPointerDown={nearest}
            onPointerLeave={() => setAt(null)}
          >
            <defs>
              <linearGradient id="area" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" stopColor="var(--accent)" stopOpacity="0.28" />
                <stop offset="1" stopColor="var(--accent)" stopOpacity="0" />
              </linearGradient>
            </defs>
            {[0, 1, 2, 3, 4].map((k) => {
              const v = lo + ((hi - lo) * (k + 0.5)) / 5
              return (
                <g key={k}>
                  <line className="grid" x1={L} x2={width - R} y1={y(v)} y2={y(v)} />
                  <text x={width - R + 8} y={y(v) + 4}>{money(v)}</text>
                </g>
              )
            })}
            {(narrow ? [-back, 0] : [-back, Math.round((-back * 2) / 3), Math.round(-back / 3), 0, ahead]).map((d) => (
              <text key={d} x={x(d)} y={H - 6} textAnchor={d === -back ? 'start' : d === ahead ? 'end' : 'middle'}>
                {d ? day(d) : 'Today'}
              </text>
            ))}
            {hist.length > 1 && <polygon fill="url(#area)" points={`${x(hist[0][0])},${H - B} ${line} ${x(hist[hist.length - 1][0])},${H - B}`} />}
            {fan.length > 1 && <polygon className="f80" points={band} />}
            {fan.length > 1 &&
              [1, 2].map((k) => <polyline key={k} className="edge" points={fan.map((f) => `${x(f[0])},${y(f[k])}`).join(' ')} />)}
            <line className="today" x1={x(0)} x2={x(0)} y1={T} y2={H - B} />
            <polyline className="past" points={line} />
            <circle className="now" cx={x(0)} cy={y(p)} r="4" />
            <g className="tag">
              <rect x={width - R + 2} y={y(p) - 10} width={R - 2} height="20" rx="4" />
              <text x={width - R + 8} y={y(p) + 4}>{money(p)}</text>
            </g>
            {hover && <line className="cursor" x1={x(at!)} x2={x(at!)} y1={T} y2={H - B} />}
            {hover?.dots.map((v, k) => <circle key={k} className="dot" cx={x(at!)} cy={y(v)} r="4.5" />)}
          </svg>
        )}
      </div>
      <figcaption className="key">
        <span><i className="k-past" />Past price (3-day median)</span>
        {fan.length > 1 && <span><i className="k-80" />{item.new_release ? 'Aims to hold the price 8 times in 10' : 'Where it should land 8 times in 10'}</span>}
        {week && <span className="key-week">In 7 days: {formatUsd(week.low)} – {formatUsd(week.high)}</span>}
      </figcaption>
    </figure>
  )
}
