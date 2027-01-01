import type { ItemSummary } from './data'

/** "AK-47 | Redline (Field-Tested)" → the finish as the title, weapon and wear under it. */
export function splitName(name: string): [string, string] {
  const m = name.match(/^(.*?) \| (.*?)(?: \(([^()]+)\))?$/)
  return m ? [m[2], [m[1], m[3]].filter(Boolean).join(' · ')] : [name, '']
}

export type SortKey = 'current_price' | 'c7' | 'c30'

/** Price filter tabs: 0 is everything, 4 is $100 and up. */
export const PRICE_TABS = ['All prices', '$1–5', '$5–20', '$20–100', '$100+']

/** Items with a 7-day forecast come first whatever the sort, then those with a value for the sort key. */
export function tableRows(items: ItemSummary[], tab: number, key: SortKey, dir: 1 | -1, stableOnly = false): ItemSummary[] {
  return items
    .filter((i) => !stableOnly || i.stability === 'stable')
    .filter((i) => !tab || (tab < 4 ? i.tier === tab : i.tier >= 4))
    .sort(
      (a, b) =>
        Number(!a.range7) - Number(!b.range7) ||
        Number(a[key] == null) - Number(b[key] == null) ||
        ((a[key] ?? 0) - (b[key] ?? 0)) * dir,
    )
}

export const CATEGORIES = ['Rifles', 'Pistols', 'SMGs', 'Heavy', 'Knives', 'Gloves', 'Stickers', 'Cases', 'Agents'] as const
export type Category = (typeof CATEGORIES)[number]

const WEAPONS: [Category, string[]][] = [
  ['Rifles', ['AK-47', 'M4A4', 'M4A1-S', 'AWP', 'Galil AR', 'FAMAS', 'AUG', 'SG 553', 'SSG 08', 'SCAR-20', 'G3SG1']],
  ['Pistols', ['Glock-18', 'USP-S', 'P2000', 'P250', 'Five-SeveN', 'Tec-9', 'CZ75-Auto', 'Dual Berettas', 'Desert Eagle', 'R8 Revolver', 'Zeus x27']],
  ['SMGs', ['MAC-10', 'MP9', 'MP7', 'MP5-SD', 'UMP-45', 'P90', 'PP-Bizon']],
  ['Heavy', ['Nova', 'XM1014', 'MAG-7', 'Sawed-Off', 'M249', 'Negev']],
]

const unprefixed = (name: string) => name.replace('StatTrak™ ', '').replace('Souvenir ', '')

/** The category of an item, from its market name alone; null for the few that fit none. */
export function categoryOf(name: string): Category | null {
  if (name.startsWith('★')) return /Gloves|Wraps/.test(name) ? 'Gloves' : 'Knives'
  if (/^Sticker( Slab)? \|/.test(name)) return 'Stickers'
  if (/\b(Case|Capsule|Package)\b/.test(name)) return 'Cases'
  const [first, rest] = unprefixed(name).split(' | ')
  if (!rest) return null
  return WEAPONS.find(([, list]) => list.includes(first))?.[0] ?? (/^(Patch|Sealed Graffiti|Music Kit|Charm)/.test(first) ? null : 'Agents')
}

const WEARS = ['Factory New', 'Minimal Wear', 'Field-Tested', 'Well-Worn', 'Battle-Scarred']
const baseName = (name: string) => unprefixed(name).replace(new RegExp(` \\((${WEARS.join('|')})\\)$`), '')
const variantLabel = (name: string) => {
  const kind = name.includes('StatTrak™') ? 'StatTrak™ ' : name.startsWith('Souvenir ') ? 'Souvenir ' : ''
  return { kind, wear: WEARS.findIndex((w) => name.endsWith(`(${w})`)) }
}

/** Every listed wear and StatTrak/Souvenir version of an item, itself included, plain first then by wear. */
export function variantsOf(items: ItemSummary[], name: string): { item: ItemSummary; label: string }[] {
  const base = baseName(name)
  return items
    .filter((i) => baseName(i.name) === base)
    .map((item) => ({ item, ...variantLabel(item.name) }))
    .filter((v) => v.wear >= 0)
    .sort((a, b) => a.kind.localeCompare(b.kind) || a.wear - b.wear)
    .map((v) => ({ item: v.item, label: v.kind + WEARS[v.wear] }))
}

/** The most expensive forecast item of each category, dearest three first: the home page's showcase. */
export function featured(items: ItemSummary[], n = 3): ItemSummary[] {
  const seen = new Set<Category | null>()
  return [...items]
    .filter((i) => i.img && i.range7)
    .sort((a, b) => b.current_price - a.current_price)
    .filter((i) => {
      const c = categoryOf(i.name)
      if (seen.has(c)) return false
      seen.add(c)
      return true
    })
    .slice(0, n)
}
