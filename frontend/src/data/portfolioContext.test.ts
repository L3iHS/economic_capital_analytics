import { describe, expect, it } from 'vitest';
import { demoPortfolio } from './dnpvAnalysis';
import { contextForWorkspace, migrateDealLink, workspaceHash } from './portfolioContext';

describe('retired control example', () => {
  it('keeps the active comparison and drops the workbook scenario focus', () => {
    expect(migrateDealLink('#deal')).toBe('#portfolio-deals');
    expect(migrateDealLink('#deal?focus=deal-scenario-1&run=abc&scenario=up')).toBe('#portfolio-deals?run=abc&scenario=up');
    expect(migrateDealLink('#deal?run=abc&deal=42')).toBe('#portfolio-deals?deal=42&run=abc');
    expect(migrateDealLink('#portfolio-deals?deal=42')).toBe('#portfolio-deals?deal=42');
  });
});

describe('factor example navigation', () => {
  const example = { portfolio: demoPortfolio, series: demoPortfolio, before: '2024-11-01', after: '2024-12-01' };

  it('keeps the example selection within factor analysis', () => {
    expect(workspaceHash('dnpv-factors', example)).toContain('portfolio=demo%3Asynthetic-monthly');
    expect(workspaceHash('npv', example)).toBe('#npv');
    expect(workspaceHash('portfolio-deals', example)).toBe('#portfolio-deals');
    expect(contextForWorkspace('npv', { ...example, run: 'saved-run' })).toEqual({ run: 'saved-run' });
  });

  it('keeps the dates of a saved portfolio across sections', () => {
    const saved = { ...example, portfolio: 'Portfolio-2026', series: 'reference:1234' };
    expect(contextForWorkspace('npv', saved)).toEqual(saved);
    expect(contextForWorkspace('portfolio-deals', saved)).toEqual(saved);
  });
});
