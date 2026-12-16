import type { ItemSummary } from './data'

/** Lower-case, drop ™★|() and collapse whitespace, so "★ Karambit | Fade" matches "karambit fade". */
export function normalize(s: string): string {
  return s.toLowerCase().replace(/[™★|()]/g, ' ').replace(/\s+/g, ' ').trim()
}

/** Items whose name contains every word of *query*, in any order. Empty query -> nothing. */
export function searchItems(items: ItemSummary[], query: string, limit = 20): ItemSummary[] {
  const words = normalize(query).split(' ').filter(Boolean)
  if (words.length === 0) return []
  const out: ItemSummary[] = []
  for (const it of items) {
    const name = normalize(it.name)
    if (words.every((w) => name.includes(w))) {
      out.push(it)
      if (out.length >= limit) break
    }
  }
  return out
}
