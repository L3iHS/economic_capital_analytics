import { expect, test } from 'vitest';
import { tenorLabel } from './tenor';

test('formats calendar and short MOEX tenors without rounding their labels', () => {
  expect(['1d', '3d', '7d', '1m', '3m', '1.5y', '30y'].map(tenorLabel)).toEqual([
    '1\u00a0дн.', '3\u00a0дн.', '7\u00a0дн.', '1\u00a0мес.', '3\u00a0мес.', '1,5\u00a0г.', '30\u00a0г.',
  ]);
  expect(tenorLabel('custom')).toBe('custom');
});
