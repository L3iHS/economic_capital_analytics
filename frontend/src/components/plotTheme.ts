import { useSyncExternalStore } from 'react';
import createPlotlyComponent from 'react-plotly.js/factory';
import Plotly from 'plotly.js-finance-dist-min';

export const Plot = createPlotlyComponent(Plotly);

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
    background: themeValue('--color-background', '#2B2927'),
    font: themeValue('--font-sans', 'Arial, sans-serif'),
    positive: themeValue('--color-positive', '#B2C0B4'),
    negative: themeValue('--color-negative', '#BFAAA4'),
    residual: themeValue('--color-residual', '#8D8880'),
    total: themeValue('--color-total', '#D9D4CB'),
  };
}

export const plotConfig = { displayModeBar: false, displaylogo: false, responsive: true, scrollZoom: false, locale: 'ru' } as const;
