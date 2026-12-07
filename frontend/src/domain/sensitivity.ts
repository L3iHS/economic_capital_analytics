/** Result of `python -m economic_capital.valuation sensitivity`; money in RUB. */
export interface CashFlowSummary {
  payments: number;
  first_payment: number;
  principal_total: number;
  interest_total: number;
  cashflow_total: number;
  ending_balance: number;
  /** Cash-flow-weighted time to payment, years (ACT/365). */
  average_life: number;
}

export interface PaymentRow {
  date: string;
  accrual_start?: string;
  accrual_days?: number;
  accrual_fraction?: number;
  days_to_payment?: number;
  opening_balance?: string;
  principal: string;
  interest: string;
  cashflow: string;
  /** Remaining principal after this payment. */
  balance: string;
  pv?: Record<string, string>;
}

export interface PaymentDiscount {
  bucket: string;
  tenor: number;
  factor: string;
  /** Annual effective rate at the tenor used to discount this payment. */
  rate: number;
}

export type PaymentDiscounting = Record<string, Record<string, PaymentDiscount>>;

export interface CurvePoint {
  bucket: string;
  tenor: number;
  factor: number;
  /** Annual effective rate implied by the factor: (1 / DF) ** (1 / tenor) - 1. */
  zero_rate: number;
}

export interface DiscountCurve {
  id: string;
  name: string;
  description: string;
  points: CurvePoint[];
}

export interface PvDelta {
  total: number;
  interest: number;
  principal: number;
}

export interface SensitivityScenario {
  id: string;
  factor: string;
  label: string;
  change: string;
  flows: CashFlowSummary;
  day_count?: string;
  payments?: PaymentRow[];
  pv: Record<string, number>;
  delta: Record<string, PvDelta>;
  curve_interaction?: Record<string, number>;
  explanation: string[];
  warnings: string[];
}

export interface CurveChange {
  curve: string;
  pv: number;
  delta: number;
  groups: { id: string; name: string; value: number }[];
  explanation: string[];
}

export interface SensitivityCheck {
  id: string;
  label: string;
  status: 'passed' | 'warning';
  detail: string;
}

export interface DealSensitivity {
  assistant_snapshot?: string;
  source: { file: string; sheet?: string };
  market?: { curve_date: string; quote_time: string; scenario_version: string };
  deal: {
    id: string;
    kind: string;
    principal: number;
    rate: number;
    report_date: string;
    maturity: string;
    period: string;
    day_count: string;
    settle_maturity: boolean;
    flows: CashFlowSummary;
    payments?: PaymentRow[];
    pv: Record<string, number>;
    warnings: string[];
  };
  curves: DiscountCurve[];
  payment_discounting?: PaymentDiscounting;
  scenarios: SensitivityScenario[];
  curve_changes: CurveChange[];
  checks: SensitivityCheck[];
  assumptions: string[];
}

const rub = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const millions = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });

export function formatRub(value: number): string {
  return `${value < 0 ? '−' : ''}${rub.format(Math.abs(value))}`;
}

export function formatSignedRub(value: number): string {
  const rounded = Math.round(value * 100) / 100;
  if (rounded === 0) return '0,00';
  return `${rounded > 0 ? '+' : '−'}${rub.format(Math.abs(rounded))}`;
}

export function formatMillions(value: number): string {
  return millions.format(value / 1e6);
}

export function formatPercent(fraction: number): string {
  const value = percent.format(Math.abs(fraction * 100));
  return `${fraction < 0 && value !== '0' ? '−' : ''}${value}%`;
}

/** Whole roubles for narrow columns; kopecks stay in the detailed tables. */
export function formatSignedWhole(value: number): string {
  const rounded = Math.round(value);
  if (rounded === 0) return '0';
  return `${rounded > 0 ? '+' : '−'}${Math.abs(rounded).toLocaleString('ru-RU')}`;
}

export function formatDate(iso: string): string {
  const [year, month, day] = iso.split('-');
  return `${day}.${month}.${year}`;
}

/** Lowest and highest annual rate of a curve, for a one-line description. */
export function rateRange(curve: DiscountCurve): [number, number] {
  const rates = curve.points.map((point) => point.zero_rate);
  return [Math.min(...rates), Math.max(...rates)];
}

/** Scenarios ordered by the size of their PV effect on the given curve. */
export function rankScenarios(result: DealSensitivity, curveId: string): SensitivityScenario[] {
  return [...result.scenarios].sort((a, b) =>
    Math.abs(b.delta[curveId]?.total ?? 0) - Math.abs(a.delta[curveId]?.total ?? 0));
}
