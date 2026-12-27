import { useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, Link } from 'react-router-dom'
import { loadItems, type ItemSummary } from '../data'
import { searchItems } from '../search'
import { ItemRowBody } from './ItemBits'

export function Search() {
  const [items, setItems] = useState<ItemSummary[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [q, setQ] = useState('')
  const [sel, setSel] = useState(0)
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    const slash = (e: globalThis.KeyboardEvent) => {
      if (e.key !== '/' || e.target instanceof HTMLInputElement) return
      e.preventDefault()
      input.current?.focus()
    }
    window.addEventListener('keydown', slash)
    return () => window.removeEventListener('keydown', slash)
  }, [])
  const { pathname } = useLocation()
  useEffect(() => {
    loadItems().then(setItems).catch(() => setFailed(true))
  }, [])
  useEffect(() => {
    setQ('')
    setOpen(false)
    input.current?.blur()
  }, [pathname])
  const results = useMemo(() => (items ? searchItems(items, q) : []), [items, q])
  useEffect(() => {
    document.querySelector('.drop .on')?.scrollIntoView({ block: 'nearest' })
  }, [sel])

  return (
    <div className="find" onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && setOpen(false)}>
      <input
        ref={input}
        value={q}
        onChange={(e) => {
          setQ(e.target.value)
          setSel(0)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setOpen(false)
          if (e.key === 'Enter' && results[sel]) navigate(`/item/${results[sel].id}`)
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            setSel(Math.max(0, Math.min(results.length - 1, sel + (e.key === 'ArrowDown' ? 1 : -1))))
          }
        }}
        placeholder={failed ? 'Search is unavailable' : 'Search skins, e.g. redline field-tested'}
        aria-label="Search items"
        autoComplete="off"
        disabled={failed}
      />
      <kbd aria-hidden="true">/</kbd>
      {open && q.trim() && items && (
        <ul className="drop">
          {results.map((it, k) => (
            <li key={it.id}>
              <Link className={k === sel ? 'row on' : 'row'} to={`/item/${it.id}`} onClick={() => setOpen(false)}>
                <ItemRowBody item={it} />
              </Link>
            </li>
          ))}
          {results.length === 0 && <li className="none muted">No items match “{q}”. Only items worth $1 or more are covered.</li>}
        </ul>
      )}
    </div>
  )
}
