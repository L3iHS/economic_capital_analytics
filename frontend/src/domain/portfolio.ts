import type { Change } from '../data/case1';
import { formatRub, formatSignedRub } from './sensitivity';

export const rub = (value: string) => `${formatRub(Number(value))} ₽`;
export const signedRub = (value: string) => `${formatSignedRub(Number(value))} ₽`;
export const currencyAmount = (value: string, currency: string) =>
  currency === 'RUB' ? rub(value) : `${formatRub(Number(value))} ${currency}`;

const effects = [
  ['settled_payments_effect', 'Погашенные платежи'],
  ['time_effect', 'Течение времени'],
  ['recalculation_effect', 'Пересчёт графика'],
  ['curve_effect', 'Изменение кривой'],
] as const;

export const availableEffects = (change: Change, market: boolean) =>
  effects.filter(([key]) => key !== 'curve_effect' || (market && change[key] !== undefined));
