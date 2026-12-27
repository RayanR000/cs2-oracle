import { describe, expect, it } from 'vitest'
import type { ItemSummary } from './data'
import { categoryOf, splitName, tableRows, variantsOf } from './table'

const item = (id: number, c7: number | null, tier = 1, forecast = true): ItemSummary => ({
  id, name: `i${id}`, tier, current_price: id, c7, range7: forecast ? [1, 2] : null,
})

describe('splitName', () => {
  it('puts the finish first', () => {
    expect(splitName('AK-47 | Redline (Field-Tested)')).toEqual(['Redline', 'AK-47 · Field-Tested'])
    expect(splitName('Sticker | fer | Berlin 2019')).toEqual(['fer | Berlin 2019', 'Sticker'])
    expect(splitName('Kilowatt Case')).toEqual(['Kilowatt Case', ''])
  })
})

describe('tableRows', () => {
  const items = [item(1, 5), item(2, 90, 1, false), item(3, null), item(4, -5, 5)]
  it('keeps unforecast items and missing values last in both directions', () => {
    expect(tableRows(items, 0, 'c7', -1).map((i) => i.id)).toEqual([1, 4, 3, 2])
    expect(tableRows(items, 0, 'c7', 1).map((i) => i.id)).toEqual([4, 1, 3, 2])
  })
  it('groups $100 and up in the last tab', () => {
    expect(tableRows(items, 4, 'c7', -1).map((i) => i.id)).toEqual([4])
  })
})

describe('categoryOf', () => {
  it('reads the category from the market name', () => {
    expect(categoryOf('StatTrak™ AK-47 | Redline (Field-Tested)')).toBe('Rifles')
    expect(categoryOf('★ Kukri Knife | Fade (Factory New)')).toBe('Knives')
    expect(categoryOf('★ Sport Gloves | Vice (Field-Tested)')).toBe('Gloves')
    expect(categoryOf('Sticker | Clavis (Foil)')).toBe('Stickers')
    expect(categoryOf('CS:GO Weapon Case')).toBe('Cases')
    expect(categoryOf("'Medium Rare' Crasswater | Guerrilla Warfare")).toBe('Agents')
    expect(categoryOf('Music Kit | Someone, Something')).toBeNull()
  })
})

describe('variantsOf', () => {
  const named = (name: string, id: number) => ({ id, name, tier: 1, current_price: 1 })
  it('groups wears and StatTrak of one finish only', () => {
    const list = [
      named('StatTrak™ AK-47 | Redline (Field-Tested)', 1),
      named('AK-47 | Redline (Well-Worn)', 2),
      named('AK-47 | Redline (Minimal Wear)', 3),
      named('AWP | Redline (Minimal Wear)', 4),
    ]
    expect(variantsOf(list, list[1].name).map((v) => [v.item.id, v.label])).toEqual([
      [3, 'Minimal Wear'],
      [2, 'Well-Worn'],
      [1, 'StatTrak™ Field-Tested'],
    ])
  })
})
