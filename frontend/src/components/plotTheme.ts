import { useSyncExternalStore } from 'react';
export { default as Plot } from './Plot';

function subscribeResize(callback: () => void) {
  window.addEventListener('resize', callback);
  return () => window.removeEventListener('resize', callback);
}

export function useViewportWidth() {
  return useSyncExternalStore(subscribeResize, () => window.innerWidth, () => 1440);
}

export function themeValue(name: string, fallback: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

export function plotTheme() {
  return {
    text: themeValue('--color-text', '#ECE7DF'),
    secondary: themeValue('--color-secondary', '#B9B3AB'),
    grid: themeValue('--color-rule', '#4B4741'),
    background: themeValue('--color-surface', '#2C2926'),
    font: themeValue('--font-sans', 'Arial, sans-serif'),
    primarySeries: themeValue('--color-accent', '#7F95AA'),
    positive: themeValue('--color-positive', '#B2C0B4'),
    secondarySeries: themeValue('--color-series-alt', '#BBA27C'),
    negative: themeValue('--color-negative', '#BFAAA4'),
    residual: themeValue('--color-residual', '#8D8880'),
    total: themeValue('--color-total', '#D9D4CB'),
  };
}

export function modernPlotLabel() {
  if (document.documentElement.dataset.dashboardDesign === 'classic') return undefined;
  return {
    bgcolor: themeValue('--color-elevated', '#19263a'),
    bordercolor: themeValue('--color-rule', '#27364c'),
    font: { family: themeValue('--font-sans', 'system-ui, sans-serif'), color: themeValue('--color-text', '#edf2fa'), size: 12 },
  };
}

export const plotConfig = { displayModeBar: false, displaylogo: false, scrollZoom: false, locale: 'ru' } as const;
