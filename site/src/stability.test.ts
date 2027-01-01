import { expect, test } from 'vitest'
import type { ItemSummary, StabilityRecord } from './data'
import { stabilityLine, stabilityMeaning, stabilityTiers } from './stability'
import { tableRows } from './table'

const none = { stable: null, typical: null, jumpy: null, all: null }
const rates = { stable: 0.962, typical: 0.9, jumpy: 0.64, all: 0.871 }
const record: StabilityRecord = {
  horizon: 3, limit: 0.1, n_dates: 30, start: '2026-11-29', end: '2026-12-28', live_from: '2027-01-02',
  rates, worst_day: { date: '2026-12-22', rate: 0.875 }, by_tier: { '1': rates, '4': none }, weekly: [],
}

test('a rate is never shown without the rate for all skins', () => {
  expect(stabilityLine(record)).toBe(
    'Over the last 30 scored days, 96% of skins rated stable stayed within 10% of their price 3 days later, against 87% of all skins.',
  )
  expect(stabilityLine(record, 'jumpy')).toContain('64% of skins rated jumpy')
  expect(stabilityLine({ ...record, rates: { ...rates, all: null } })).toBeNull()
  expect(stabilityLine(null)).toBeNull()
})

test('thin price groups are left out', () => expect(stabilityTiers(record)).toEqual(['1']))

test('jumpy names no direction', () => expect(stabilityMeaning('jumpy')).toContain('up or down'))

test('the stable filter keeps only stable items', () => {
  const item = (id: number, stability: ItemSummary['stability']): ItemSummary => ({ id, name: `i${id}`, tier: 1, current_price: id, stability })
  const items = [item(1, 'stable'), item(2, 'jumpy'), item(3, null), item(4, 'stable')]
  expect(tableRows(items, 0, 'current_price', -1, true).map((i) => i.id)).toEqual([4, 1])
  expect(tableRows(items, 0, 'current_price', -1)).toHaveLength(4)
})
