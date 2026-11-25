export interface ReportDates {
  before_date: string;
  after_date: string;
}

export interface Parameters extends ReportDates {
  input?: never;
  count: number;
  seed: number;
  discount_rate: string;
  valuation?: 'flat' | 'team2';
  portfolio?: PortfolioOptions;
}

interface UploadedParameters extends ReportDates {
  input: 'uploaded';
  count: number;
  valuation: 'team2' | 'reference';
}

export interface PortfolioOptions {
  shares: [number, number, number, number];
  term_months: [number, number];
  periods: (1 | 3)[];
  principal: [number, number];
  rate_bps: [number, number];
}

export const creditPortfolio: PortfolioOptions = {
  shares: [34, 33, 33, 0], term_months: [2, 36], periods: [1, 3],
  principal: [100_000, 5_000_000], rate_bps: [500, 2000],
};

export const dealTypes = ['ANN', 'RGM', 'SIMPLE', 'DEPOSIT'] as const;
export type Composition = Record<typeof dealTypes[number], number>;

export interface Change {
  pv_before: string;
  pv_after: string;
  delta_pv: string;
  settled_payments_effect: string;
  time_effect: string;
  recalculation_effect: string;
  curve_effect?: string;
}

export interface DnpvChange {
  before: string;
  after: string;
  delta: string;
}

export type DnpvInteractionFactor = 'time' | 'cashflows' | 'curves';

export interface DnpvAttribution extends DnpvChange {
  factors: Record<DnpvInteractionFactor | 'settled_payments' | 'entries' | 'exits', string>;
  interactions: { factors: DnpvInteractionFactor[]; contribution: string }[];
  rounding_adjustment: string;
}

export interface Deal extends Change {
  deal_id: string;
  principal_before: string;
  principal_after: string;
  scenarios?: Record<string, Change>;
  dnpv?: Record<string, DnpvChange>;
}

interface Summary {
  matched_deals: number;
  closed_deals: number;
  entered_deals?: number;
  exited_deals?: number;
  cashflow_rows_before: number;
  cashflow_rows_after: number;
  portfolio: Change;
  composition?: Composition;
  scenarios?: Record<string, Change & { stress_delta_before?: string; stress_delta_after?: string }>;
  dnpv?: Record<string, DnpvAttribution>;
  curve_source?: {
    mode: 'reference';
    file: string;
    reference_date: string;
    scenarios: Record<string, string>;
  };
  market?: {
    source_before: { curve_date: string; quote_time: string };
    source_after: { curve_date: string; quote_time: string };
    scenario_version: string;
    scenarios: Record<string, string>;
  };
}

export interface Run {
  id: string;
  status: 'running' | 'completed' | 'failed';
  parameters: Parameters | UploadedParameters;
  processed: number;
  summary: Summary | null;
  error: string | null;
  phase?: 'loading_curves' | 'calculating' | null;
}

export interface DealPage {
  total: number;
  items: Deal[];
}

export type PaymentPeriod = 'before' | 'after';

export interface Payment {
  date: string;
  principal: string;
  interest: string;
  cashflow: string;
  balance: string;
}

export interface DealPaymentPage {
  summary: Deal;
  closed: boolean;
  currency: string | null;
  total: number;
  items: Payment[];
}

export interface PaymentTotals {
  principal: string;
  interest: string;
  cashflow: string;
  payment_count: number;
}

export interface PortfolioPaymentOverview {
  report_date: string;
  currencies: {
    currency: string;
    months: (PaymentTotals & { month: string })[];
    later: PaymentTotals;
  }[];
}

export const portfolioRunKey = 'case1-portfolio-run';
export const portfolioRunQuery = 'portfolio_run';

export function initialPortfolioRunId() {
  const linked = new URLSearchParams(window.location.search).get(portfolioRunQuery);
  return linked && /^[a-f0-9]{32}$/.test(linked) ? linked : sessionStorage.getItem(portfolioRunKey);
}

export const runPath = (id: string) => `/api/case1/runs/${encodeURIComponent(id)}`;

export async function requestCase1<T>(path: string, signal: AbortSignal, parameters?: object): Promise<T> {
  const response = await fetch(path, {
    signal,
    ...(parameters && {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(parameters),
    }),
  });
  if (!response.ok) {
    const error: { detail?: unknown } | null = await response.json().catch(() => null);
    const detail = error?.detail;
    if (typeof detail === 'string') throw new Error(detail);
    if (response.status === 422) {
      const reasons = Array.isArray(detail) ? detail.map((item: { msg?: string }) =>
        item.msg?.replace(/^Value error, /, '')).filter(Boolean) : [];
      throw new Error(reasons.join(' ') || 'Проверьте параметры портфеля и оценки.');
    }
    throw new Error(`Сервис расчёта недоступен (HTTP ${response.status}).`);
  }
  return response.json() as Promise<T>;
}
