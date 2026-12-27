import { useSyncExternalStore } from 'react'

const KEY = 'cs2oracle.watch'
const listeners = new Set<() => void>()
const read = (): number[] => {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(v) ? v : []
  } catch {
    return []
  }
}
let watched = read()

function toggle(id: number) {
  watched = watched.includes(id) ? watched.filter((x) => x !== id) : [...watched, id]
  try {
    localStorage.setItem(KEY, JSON.stringify(watched))
  } catch {
    // Storage is blocked: the list lasts for this visit.
  }
  listeners.forEach((f) => f())
}

/** Item ids the visitor starred, kept in this browser only. */
export const useWatched = () =>
  useSyncExternalStore(
    (f) => {
      listeners.add(f)
      return () => listeners.delete(f)
    },
    () => watched,
  )

export function Star({ id, label }: { id: number; label?: boolean }) {
  const on = useWatched().includes(id)
  return (
    <button
      type="button"
      className={label ? 'star labelled' : 'star'}
      aria-pressed={on}
      aria-label={on ? 'Remove from watchlist' : 'Add to watchlist'}
      onClick={(e) => {
        e.stopPropagation()
        toggle(id)
      }}
    >
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
        <path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z" />
      </svg>
      {label && (on ? 'In your watchlist' : 'Add to watchlist')}
    </button>
  )
}
