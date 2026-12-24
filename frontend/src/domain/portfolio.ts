import type { Change } from '../data/case1';
import { demoPortfolio } from '../data/dnpvAnalysis';
import { formatRub, formatSignedRub } from './sensitivity';

export const rub = (value: string) => `${formatRub(Number(value))} ₽`;
export const signedRub = (value: string) => `${formatSignedRub(Number(value))} ₽`;
export const currencyAmount = (value: string, currency: string) =>
  currency === 'RUB' ? rub(value) : `${formatRub(Number(value))} ${currency}`;

export const displayCurveName = (name: string) => name.replace(/ \(Excel\)$/, '');

export const reviewPortfolio = 'local-review';

export function displayPortfolioName(id?: string, label?: string) {
  if (id === reviewPortfolio) return 'Контрольный портфель';
  if (id === demoPortfolio) return 'Учебный портфель · 2024';
  if (label && label !== id) return label;
  return id || 'Загруженный портфель';
}

export function displayCurveSeries(id: string, name: string, index?: number) {
  if (id.includes(':custom-')) return `MOEX + ${name} · ${id.split('-').at(-1)}`;
  const label = id.startsWith('reference:') ? 'Контрольные кривые' : id.startsWith('team2:') ? 'Кривые MOEX' : name;
  return index === undefined ? label : `${label} · серия ${index + 1}`;
}

const effects = [
  ['settled_payments_effect', 'Погашенные платежи'],
  ['time_effect', 'Течение времени'],
  ['recalculation_effect', 'Пересчёт графика'],
  ['curve_effect', 'Изменение кривой'],
] as const;

export const availableEffects = (change: Change, market: boolean) =>
  effects.filter(([key]) => key !== 'curve_effect' || (market && change[key] !== undefined));
