import { describe, expect, it } from 'vitest';
import { demoResults } from '../data/scenarios';
import { deriveOverview, factorShare, formatSigned, formatValue } from './analysis';
import type { AnalysisResult } from './types';

describe('financial decomposition', () => {
  it.each(['growth', 'decline', 'near-zero', 'large-residual'] as const)('%s conserves the measured change', (id) => {
    const result = demoResults[id];
    const change = result.values.after! - result.values.before!;
    const contributions = result.factors.reduce((sum, factor) => sum + factor.value, 0);
    expect(contributions + result.residual!).toBeCloseTo(change, 10);
    expect(deriveOverview(result).balanceStatus).toBe('balanced');
  });

  it('counts the residual once, separately from attributed factors', () => {
    const result = demoResults.growth;
    const overview = deriveOverview(result);
    expect(overview.delta).toBe(15);
    expect(overview.factorTotal).toBe(11);
    expect(overview.accountedChange).toBe(15);
    expect(overview.accountedChange).not.toBe(19);
    expect(result.factors.map((factor) => factor.id)).not.toContain('residual');
    expect(overview.relativeChange).toBe(15);
  });

  it('detects a broken decomposition rather than treating fixture labels as proof', () => {
    const result = { ...demoResults.growth, residual: 5 };
    const overview = deriveOverview(result);
    expect(overview.balanceStatus).toBe('unbalanced');
    expect(overview.balanceGap).toBe(-1);
    expect(overview.summary).toContain('не совпадает');
  });

  it('keeps the largest signed contributions correct when the metric declines', () => {
    const overview = deriveOverview(demoResults.decline);
    expect(overview.delta).toBe(-15);
    expect(overview.largestNegative?.id).toBe('rates');
    expect(overview.largestNegative?.value).toBe(-8);
    expect(overview.largestPositive?.id).toBe('risk');
    expect(overview.largestPositive?.value).toBe(3);
    expect(overview.summary).toContain('положительный вклад: Риск (+3');
    expect(overview.summary).toContain('отрицательный вклад: Ставки (−8');
    expect(overview.summary).toContain('не доказывают причинность');
  });

  it.each(['growth', 'decline', 'large-residual'] as const)('%s signed shares sum to 100% including the residual', (id) => {
    const result = demoResults[id];
    const overview = deriveOverview(result);
    const shares = result.factors.map((factor) => factorShare(factor.value, overview.delta, overview.scale)!);
    expect(shares.reduce((sum, share) => sum + share, 0) + overview.residualShare!).toBeCloseTo(100, 10);
  });

  it('uses the delta sign rather than absolute magnitudes for shares', () => {
    expect(factorShare(-3, 15)).toBe(-20);
    expect(factorShare(3, -15)).toBe(-20);
    expect(factorShare(-8, -15)).toBeCloseTo(53.3333333333);
    expect(factorShare(0, -15)).toBe(0);
  });

  it('suppresses unstable percentages while preserving absolute near-zero changes', () => {
    const overview = deriveOverview(demoResults['near-zero']);
    expect(overview.delta).toBeCloseTo(0.00001, 10);
    expect(overview.factorTotal).toBeCloseTo(0.00001, 10);
    expect(overview.nearZero).toBe(true);
    expect(overview.sharesAvailable).toBe(false);
    expect(overview.residualShare).toBeNull();
    expect(factorShare(3, overview.delta, overview.scale)).toBeNull();
    expect(overview.summary).toContain('доли не показываются');
  });

  it('scales the near-zero policy to the metric magnitude', () => {
    expect(factorShare(10, 10, 1e9)).toBeNull();
    expect(factorShare(10, 10, 100)).toBe(100);
  });

  it('distinguishes measured zero from unavailable amounts', () => {
    const result: AnalysisResult = {
      ...demoResults.growth,
      values: { before: 0, after: 0 },
      factors: [], residual: 0,
    };
    const overview = deriveOverview(result);
    expect(overview.delta).toBe(0);
    expect(overview.factorTotal).toBe(0);
    expect(overview.accountedChange).toBe(0);
    expect(overview.balanceStatus).toBe('balanced');
    expect(overview.relativeChange).toBeNull();
    expect(overview.largestPositive).toBeNull();
    expect(overview.largestNegative).toBeNull();
    expect(factorShare(0, 0)).toBeNull();
    expect(formatValue(0)).toBe('0');
    expect(formatSigned(-0)).toBe('0');
    expect(formatValue(null)).toBe('—');
    expect(formatSigned(null)).toBe('—');
  });

  it('does not claim attribution or turn an unknown residual into zero', () => {
    const result = demoResults['insufficient-data'];
    const overview = deriveOverview(result);
    expect(result.values).toEqual({ before: 100, after: 115 });
    expect(result.factors).toEqual([]);
    expect(result.residual).toBeNull();
    expect(overview.delta).toBe(15);
    expect(overview.factorTotal).toBeNull();
    expect(overview.accountedChange).toBeNull();
    expect(overview.balanceGap).toBeNull();
    expect(overview.balanceStatus).toBe('unavailable');
    expect(overview.sharesAvailable).toBe(false);
    expect(overview.summary).toContain('100 → 115');
    expect(overview.summary).toContain('Вклады и остаток не оценены');
  });

  it('handles a completely missing comparison without arithmetic on null', () => {
    const overview = deriveOverview(demoResults.empty);
    expect(overview.delta).toBeNull();
    expect(overview.relativeChange).toBeNull();
    expect(overview.balanceStatus).toBe('unavailable');
    expect(overview.nearZero).toBe(false);
    expect(overview.summary).toContain('отсутствуют');
  });

  it('does not present nonfinite input as measured data', () => {
    const result = { ...demoResults.growth, values: { before: NaN, after: 115 } };
    expect(deriveOverview(result).delta).toBeNull();
    expect(factorShare(Infinity, 15)).toBeNull();
    expect(formatValue(NaN)).toBe('—');
  });

  it('checks accounting without inventing measurements of quality or stability', () => {
    for (const result of Object.values(demoResults)) {
      expect(result.origin.kind).toBe('demo');
      for (const id of ['quality', 'stability', 'interactions']) {
        expect(result.checks.find((check) => check.id === id)?.status).toBe('not-evaluated');
      }
    }
    expect(demoResults.growth.checks.find((check) => check.id === 'balance')?.status).toBe('passed');
    expect(demoResults['insufficient-data'].checks.find((check) => check.id === 'balance')?.status).toBe('not-evaluated');
  });
});
