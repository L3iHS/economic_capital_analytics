import { expect, test } from 'vitest';
import { fromBucket, fromMarket, toBuckets } from './customCurves';
import type { Row, Snapshot } from './customCurves';

const first: Row = { term: '1', unit: 'd', rate: '9,875', shock: '12,5' };

test('uses contiguous ACT/365 and month boundaries to six places', () => {
  const intervals = toBuckets([first, { ...first, term: '3' }, { ...first, term: '7' },
    { ...first, unit: 'm' }, { ...first, term: '3', unit: 'm' }]);
  expect(intervals.map(b => b.upper_years)).toEqual(['0.00274', '0.008219', '0.019178', '0.083333', '0.25']);
  expect(intervals.map(b => b.lower_years)).toEqual(['0', ...intervals.slice(0, -1).map(b => b.upper_years)]);
  expect(intervals[0]).toMatchObject({ absolute_rate_pct: '9.875', shock_bps: '12.5' });
  expect(toBuckets(intervals.map(fromBucket))).toEqual(intervals);
});

test('rejects invalid numbers, rates after shock, overlapping or indistinguishable maturities', () => {
  for (const patch of [{ term: '' }, { rate: '10e3' }, { rate: '1.0000001' }, { rate: '-99', shock: '-100' },
    { shock: '10001' }, { rate: '100', shock: '0.000001' }]) {
    expect(() => toBuckets([{ ...first, ...patch }])).toThrow();
  }
  expect(() => toBuckets([first, { ...first, term: '0.00274', unit: 'y' }])).toThrow();
  expect(() => toBuckets(Array(101).fill(first))).toThrow();
});

test('copies market terms and converts fractional rates to percent and shocks to basis points', () => {
  const snapshot: Snapshot = { date: '2022-08-31', quote_time: '18:00', terms: [
    { label: '1d', end: '2022-09-01', years: '0.002740' },
    { label: '1m', end: '2022-09-30', years: '0.083333' }],
  curves: [{ id: 'base', name: 'База', rates: ['0.11', '0.1025'], factors: [] },
    { id: 'stress', name: 'Стресс', rates: ['0.12125', '0.0925'], factors: [] }] };
  expect(fromMarket(snapshot, 'stress')).toEqual([
    { term: '1', unit: 'd', rate: '11', shock: '112.5' },
    { term: '1', unit: 'm', rate: '10.25', shock: '-100' },
  ]);
  expect(fromMarket(snapshot, 'base').map(r => r.shock)).toEqual(['0', '0']);
});
