import type { AnalysisResult, FactorContribution } from './types';

/** Suppress shares when |delta| <= 0.0001% of the metric's magnitude.
 * The floor of 1 also protects comparisons around zero. This is a display
 * policy, not a statistical test or a statement about model quality.
 */
export const SHARE_RELATIVE_THRESHOLD = 1e-6;
export const BALANCE_RELATIVE_TOLERANCE = 1e-9;

export interface Overview {
  delta: number | null;
  relativeChange: number | null;
  factorTotal: number | null;
  accountedChange: number | null;
  balanceGap: number | null;
  balanceStatus: 'balanced' | 'unbalanced' | 'unavailable';
  balanceTolerance: number;
  scale: number;
  nearZero: boolean;
  sharesAvailable: boolean;
  residualShare: number | null;
  largestPositive: FactorContribution | null;
  largestNegative: FactorContribution | null;
  summary: string;
}

function finite(value: number | null): value is number {
  return value !== null && Number.isFinite(value);
}

/** A share is signed relative to delta: an opposing contribution is negative,
 * including when delta itself is negative. Call with overview.scale so the
 * suppression rule matches the metric's magnitude.
 */
export function factorShare(
  value: number | null,
  delta: number | null,
  scale = 1,
): number | null {
  if (!finite(value) || !finite(delta)) return null;
  const safeScale = Number.isFinite(scale) ? Math.max(1, Math.abs(scale)) : 1;
  if (Math.abs(delta) <= SHARE_RELATIVE_THRESHOLD * safeScale) return null;
  if (value === 0) return 0;
  return (value / delta) * 100;
}

const valueFormatter = new Intl.NumberFormat('ru-RU', {
  maximumFractionDigits: 6,
});

export function formatValue(value: number | null): string {
  if (!finite(value)) return '—';
  return valueFormatter.format(Object.is(value, -0) ? 0 : value);
}

export function formatSigned(value: number | null): string {
  if (!finite(value)) return '—';
  const magnitude = formatValue(Math.abs(value));
  if (value > 0) return `+${magnitude}`;
  if (value < 0) return `−${magnitude}`;
  return '0';
}

export function deriveOverview(result: Pick<AnalysisResult, 'values' | 'metric' | 'factors' | 'residual' | 'attribution'>): Overview {
  const { before, after } = result.values;
  const measured = finite(before) && finite(after);
  const delta = measured ? after - before : null;
  const scale = Math.max(1, finite(before) ? Math.abs(before) : 0, finite(after) ? Math.abs(after) : 0);
  const attributed = result.attribution.status === 'available'
    && result.factors.every((factor) => finite(factor.value));
  const factorTotal = attributed
    ? result.factors.reduce((sum, factor) => sum + factor.value, 0)
    : null;
  const accountedChange = factorTotal !== null && finite(result.residual)
    ? factorTotal + result.residual
    : null;
  const balanceGap = delta !== null && accountedChange !== null
    ? delta - accountedChange
    : null;
  const contributionScale = attributed
    ? result.factors.reduce((sum, factor) => sum + Math.abs(factor.value), 0)
    : 0;
  const balanceTolerance = BALANCE_RELATIVE_TOLERANCE
    * Math.max(scale, contributionScale, finite(result.residual) ? Math.abs(result.residual) : 0);
  const balanceStatus = balanceGap === null ? 'unavailable'
    : Math.abs(balanceGap) <= balanceTolerance ? 'balanced' : 'unbalanced';
  const nearZero = delta !== null && Math.abs(delta) <= SHARE_RELATIVE_THRESHOLD * scale;
  const sharesAvailable = attributed && delta !== null && !nearZero;
  const largestPositive = attributed ? result.factors.filter((factor) => factor.value > 0)
    .reduce<FactorContribution | null>((largest, factor) =>
      !largest || factor.value > largest.value ? factor : largest, null) : null;
  const largestNegative = attributed ? result.factors.filter((factor) => factor.value < 0)
    .reduce<FactorContribution | null>((largest, factor) =>
      !largest || factor.value < largest.value ? factor : largest, null) : null;

  const unit = result.metric.unit;
  const parts = measured
    ? [`${result.metric.name}: ${formatValue(before)} → ${formatValue(after)} ${unit}; изменение ${formatSigned(delta)} ${unit}.`]
    : ['Значения для сравнения периодов отсутствуют.'];
  if (!attributed) {
    parts.push(result.attribution.reason ?? 'Факторная атрибуция недоступна.');
    parts.push('Вклады и остаток не оценены.');
  } else {
    if (largestPositive) parts.push(`Наибольший положительный вклад: ${largestPositive.name} (${formatSigned(largestPositive.value)} ${unit}).`);
    if (largestNegative) parts.push(`Наибольший отрицательный вклад: ${largestNegative.name} (${formatSigned(largestNegative.value)} ${unit}).`);
    parts.push(finite(result.residual)
      ? `Остаток: ${formatSigned(result.residual)} ${unit}.`
      : 'Остаток не оценен; баланс разложения проверить нельзя.');
    if (nearZero) parts.push('Изменение близко к нулю: доли не показываются.');
    if (balanceStatus === 'unbalanced') parts.push('Сумма вкладов и остатка не совпадает с изменением.');
  }
  parts.push('Демонстрационный результат; вклады не доказывают причинность.');

  return {
    delta,
    relativeChange: measured && before !== 0 ? ((after - before) / Math.abs(before)) * 100 : null,
    factorTotal,
    accountedChange,
    balanceGap,
    balanceStatus,
    balanceTolerance,
    scale,
    nearZero,
    sharesAvailable,
    residualShare: sharesAvailable ? factorShare(result.residual, delta, scale) : null,
    largestPositive,
    largestNegative,
    summary: parts.join(' '),
  };
}
