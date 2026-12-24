import { describe, expect, it } from 'vitest';
import generated from './deal-sensitivity.json';
import type { DealSensitivity } from '../domain/sensitivity';
import { formatSignedRub, rankScenarios, rateRange } from '../domain/sensitivity';

const result = generated as DealSensitivity;

describe('generated deal sensitivity', () => {
  const curveIds = result.curves.map((curve) => curve.id);

  it('has a PV for the base deal and every scenario on every curve', () => {
    expect(curveIds[0]).toBe('base');
    for (const id of curveIds) {
      expect(result.deal.pv[id]).toBeTypeOf('number');
      for (const scenario of result.scenarios) expect(scenario.delta[id]).toBeDefined();
    }
  });

  it('balances every scenario delta into interest and principal legs', () => {
    for (const scenario of result.scenarios) for (const id of curveIds) {
      const delta = scenario.delta[id]!;
      expect(Math.abs(delta.total - delta.interest - delta.principal)).toBeLessThan(0.02);
      expect(Math.abs(scenario.pv[id]! - result.deal.pv[id]! - delta.total)).toBeLessThan(0.02);
    }
  });

  it('splits each curve change by term without a residual', () => {
    for (const change of result.curve_changes) {
      const sum = change.groups.reduce((total, group) => total + group.value, 0);
      expect(Math.abs(sum - change.delta)).toBeLessThan(0.05);
    }
  });

  it('reproduces the workbook checks', () => {
    expect(result.checks.length).toBeGreaterThan(0);
    expect(result.checks.every((check) => check.status === 'passed')).toBe(true);
  });

  it('ranks scenarios by absolute effect and formats signs', () => {
    const ranked = rankScenarios(result, 'base');
    expect(Math.abs(ranked[0]!.delta.base!.total)).toBeGreaterThanOrEqual(Math.abs(ranked.at(-1)!.delta.base!.total));
    expect(formatSignedRub(-0.001)).toBe('0,00');
    expect(formatSignedRub(-1.5)).toBe('−1,50');
    const [low, high] = rateRange(result.curves[0]!);
    expect(low).toBeLessThanOrEqual(high);
  });
});
