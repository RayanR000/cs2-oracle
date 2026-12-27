import type { CSSProperties } from 'react'
import { formatUsd, type ItemSummary } from '../data'
import { splitName } from '../table'

/** Sets --rarity, which the glows and dots read. */
export const rarity = (color?: string | null) => (color ? ({ '--rarity': color } as CSSProperties) : undefined)

export const Thumb = ({ src, color, className = 'thumb' }: { src?: string | null; color?: string | null; className?: string }) =>
  src ? (
    <img className={className} style={rarity(color)} src={src} alt="" loading="lazy" />
  ) : (
    <span className={className} />
  )

export function ItemName({ name }: { name: string }) {
  const [title, sub] = splitName(name)
  return (
    <span className="nm">
      <b>{title}</b>
      <small>{sub}</small>
    </span>
  )
}

export function Change({ v }: { v?: number | null }) {
  if (v == null) return <span className="muted">—</span>
  return <span className={v > 0 ? 'up' : v < 0 ? 'down' : 'muted'}>{`${v > 0 ? '+' : ''}${v.toFixed(1)}%`}</span>
}

export const ItemRowBody = ({ item }: { item: ItemSummary }) => (
  <>
    <Thumb src={item.img} color={item.color} />
    <ItemName name={item.name} />
    <span className="price">{formatUsd(item.current_price)}</span>
    <span className="price">
      <Change v={item.c7} />
    </span>
  </>
)

export function Sparkline({ values }: { values?: (number | null)[] }) {
  const seen = (values ?? []).filter((v): v is number => v != null)
  if (!values || seen.length < 2) return null
  const lo = Math.min(...seen)
  const hi = Math.max(...seen)
  let d = ''
  values.forEach((v, k) => {
    if (v == null) return
    const x = (k / (values.length - 1)) * 108 + 1
    const y = 29 - (hi > lo ? (v - lo) / (hi - lo) : 0.5) * 26
    d += `${d ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`
  })
  return (
    <svg className={`spark ${seen[seen.length - 1] >= seen[0] ? 'up' : 'down'}`} viewBox="0 0 110 32" aria-hidden="true">
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  )
}
