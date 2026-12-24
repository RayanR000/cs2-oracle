import { expect, test } from 'vitest'
import { RATING_NAME, ratingLine, recordLine, signedPct, tone } from './ratings'

const figures = { beat: 0.4, top: -0.02, market: -0.01, bottom: 0.01 }

test('no rating text promises a price direction or gives a call', () => {
  for (const label of ['strong', 'above', 'average', 'below', 'weak'] as const) {
    const line = ratingLine({ label, place: 1200, of: 1300 })
    expect(line).toContain('the market')
    expect(line).toContain('Ranked 1,200 of 1,300.')
    expect(`${line} ${RATING_NAME[label]}`).not.toMatch(/\b(buy|sell|rise|fall)\b/i)
  }
})

test('signedPct and tone agree on what counts as zero', () => {
  expect(signedPct(0.0123)).toBe('+1.2%')
  expect(signedPct(-0.0123)).toBe('−1.2%')
  expect(signedPct(-0.0002)).toBe('0.0%')
  expect([tone(0.0123), tone(-0.0123), tone(-0.0002)]).toEqual(['up', 'down', 'muted'])
})

test('the record line states a losing record as plainly as a winning one', () => {
  expect(recordLine({ days: [], groups: {}, summary: { ...figures, n_days: 20, days_won: 3 } })).toBe(
    'Over the last 20 finished days, 40% of strong picks beat the market (50% would be a coin flip).',
  )
  expect(recordLine({ days: [], groups: {}, summary: null })).toBe('No picks have finished their 7 days yet.')
})

test('a price group reports its own record, never the overall one', () => {
  const picks = { days: [], groups: { '3': { n_days: 9, beat: 0.45 } }, summary: { ...figures, n_days: 20, days_won: 3 } }
  expect(recordLine(picks, '3')).toBe(
    'Over the last 9 finished days, 45% of the strongest $20–100 skins beat the typical $20–100 skin (50% would be a coin flip).',
  )
  expect(recordLine(picks, '2')).toBe('No picks have finished their 7 days yet.')
})
