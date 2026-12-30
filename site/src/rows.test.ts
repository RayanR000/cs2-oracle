import { expect, test } from 'vitest'
import { accuracyLine, newReleaseLine, rangeRows, windowLabel } from './rows'

test('rangeRows always returns four rows; a missing horizon is null', () => {
  const rows = rangeRows({
    id: 1, name: 'x', tier: 2, current_price: 14.2, forecast_date: '2026-12-16',
    ranges: { '3': { low: 13.1, high: 15.4 }, '7': { low: 12.6, high: 16.1 } },
  })
  expect(rows.map((r) => r.label)).toEqual(['3 days', '7 days', '14 days', '30 days'])
  expect(rows[0]).toMatchObject({ horizon: 3, low: '$13.10', high: '$15.40', wide: null })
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

test('rangeRows shows the 95% range when the export has one', () => {
  const rows = rangeRows({
    id: 1, name: 'x', tier: 2, current_price: 15.39, forecast_date: '2026-12-23',
    ranges: { '3': { low: 14.42, high: 16.58, low95: 12.93, high95: 18.49 } },
  })
  expect(rows[0].wide).toBe('$12.93 – $18.49')
})

test('accuracyLine adds the 95% rate when there is one', () => {
  const acc = { window_dates: 30, by_tier: { '3': { '2': 0.76 } }, by_tier_95: { '3': { '2': 0.954 } }, weekly: [] }
  expect(accuracyLine(acc, 2, 3)).toBe(
    'Past 3-day ranges for $5–20 items were right 76% of the time (last 30 days; target 80%); the 95% range, 95%',
  )
})

test('newReleaseLine shows both windows, and says so when there is no record', () => {
  const acc = {
    window_dates: 30, by_tier: {}, weekly: [],
    new_releases: { horizon: 3, start: '2026-11-27', end: '2026-12-26', hit_rate: 0.631, hit_rate_95: 0.88, recent_dates: 7, recent_hit_rate: 0.522 },
  }
  expect(newReleaseLine(acc)).toBe(
    'Past 3-day ranges for new releases were right 63% of the time over the last 30 scored days, and 52% over the last 7 (target 80%); the 95% range, 88%',
  )
  expect(newReleaseLine({ ...acc, new_releases: null })).toBe('Not enough scored forecasts yet for new releases')
})
