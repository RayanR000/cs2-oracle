import { expect, test } from 'vitest'
import { accuracyLine, rangeRows, windowLabel } from './rows'

test('rangeRows always returns four rows; a missing horizon is null', () => {
  const rows = rangeRows({
    id: 1, name: 'x', tier: 2, current_price: 14.2, forecast_date: '2026-12-16',
    ranges: { '3': { low: 13.1, high: 15.4 }, '7': { low: 12.6, high: 16.1 } },
  })
  expect(rows.map((r) => r.label)).toEqual(['3 days', '7 days', '14 days', '30 days'])
  expect(rows[0]).toMatchObject({ horizon: 3, low: '$13.10', high: '$15.40' })
  expect(rows[3]).toMatchObject({ horizon: 30, low: null, high: null })
})

test("accuracyLine shows the rate, or 'not enough' for a null cell", () => {
  const acc = { window_dates: 30, by_tier: { '3': { '2': 0.76, '3': null } }, weekly: [] }
  expect(accuracyLine(acc, 2, 3)).toBe(
    'Past 3-day ranges for $5–20 items were right 76% of the time (last 30 days; target 80%)',
  )
  expect(accuracyLine(acc, 3, 3)).toBe('Not enough scored forecasts yet for $20–100 items')
  expect(accuracyLine(acc, 2, 30)).toBe('Not enough scored forecasts yet for $5–20 items')
})

test('windowLabel gives each horizon its own scored dates, or null', () => {
  const acc = {
    window_dates: 30,
    windows: { '3': { start: '2026-11-14', end: '2026-12-13' }, '30': null },
    by_tier: {},
    weekly: [],
  }
  expect(windowLabel(acc, 3)).toBe('Nov 14 – Dec 13')
  expect(windowLabel(acc, 30)).toBeNull()
  expect(windowLabel({ window_dates: 30, by_tier: {}, weekly: [] }, 7)).toBeNull()
})
