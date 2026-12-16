import { expect, test } from 'vitest'
import { searchItems } from './search'
import { staleDays, formatUsd } from './data'

const items = [
  { id: 1, name: 'StatTrak™ AK-47 | Redline (Field-Tested)', tier: 2, current_price: 14.2 },
  { id: 2, name: '★ Karambit | Fade (Factory New)', tier: 5, current_price: 1500 },
  { id: 3, name: 'AK-47 | Slate (Minimal Wear)', tier: 1, current_price: 3.1 },
]

test('search is case-insensitive, ignores ™★|() and matches words in any order', () => {
  expect(searchItems(items, 'stattrak ak redline').map((i) => i.id)).toEqual([1])
  expect(searchItems(items, 'redline stattrak').map((i) => i.id)).toEqual([1])
  expect(searchItems(items, '★ karambit').map((i) => i.id)).toEqual([2])
  expect(searchItems(items, 'ak-47').map((i) => i.id).sort()).toEqual([1, 3])
  expect(searchItems(items, '|')).toEqual([])
  expect(searchItems(items, '   ')).toEqual([])
})

test('search caps results', () => {
  const many = Array.from({ length: 50 }, (_, i) => ({ id: i, name: `Case ${i}`, tier: 1, current_price: 1 }))
  expect(searchItems(many, 'case').length).toBe(20)
  expect(searchItems(many, 'case', 5).length).toBe(5)
})

test('staleDays', () => {
  expect(staleDays('2026-12-16', new Date('2026-12-17T10:00:00'))).toBe(1)
  expect(staleDays('2026-12-12', new Date('2026-12-17T10:00:00'))).toBe(5)
})

test('formatUsd', () => {
  expect(formatUsd(1240)).toBe('$1,240.00')
  expect(formatUsd(14.2)).toBe('$14.20')
})
