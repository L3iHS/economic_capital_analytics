export const analysisPath = '/api/case1/dnpv-analysis';
export const demoPortfolio = 'demo:synthetic-monthly';
export type Method = 'direct' | 'model';
export type Contributions = Record<string, string>;

export interface AnalysisSeries {
  id: string;
  label: string;
  currency: string;
  dates: string[];
  scenarios: Record<string, string>;
  missing_dates: string[];
}

export interface AnalysisSources {
  portfolios: { id: string; label: string; model: boolean }[];
  series: AnalysisSeries[];
}

interface Transition {
  before: string;
  after: string;
  delta: string;
  contributions: Contributions;
  residual: string;
  predicted_delta?: string;
  holdout?: boolean;
}

export interface ModelQuality {
  train_from: string;
  train_through: string;
  test_from: string;
  test_through: string;
  train_rows: number;
  test_rows: number;
  test_transitions: number;
  deal_mae: string;
  delta_mae: string;
  no_change_mae: string;
}

export interface AnalysisResult {
  method: Method;
  history: Transition[];
  gaps: { before: string; after: string }[];
  selected: Transition & {
    dnpv_before: string;
    dnpv_after: string;
    rounding: string;
    interactions: { factors: string[]; contribution: string }[];
    deals: { deal_id: string; product: string | null; delta: string; contributions: Contributions }[];
    segments: { product: string; contributions: Contributions }[];
    quality?: ModelQuality;
    schedule_drivers?: { contributions: Contributions; interaction: string; other: string };
  };
}

const labels: Record<string, string> = {
  time: 'Течение времени', cashflows: 'График платежей', curves: 'Кривые дисконтирования',
  settled_payments: 'Прошедшие платежи', entries: 'Новые сделки', exits: 'Выбывшие сделки',
  balance: 'Остаток долга', contract_rate: 'Договорная ставка', remaining_days: 'Остаточный срок',
  accrued_interest: 'Начисленные проценты', payment_period: 'Периодичность платежей',
  product: 'Вид сделки', market_rate: 'Базовая рыночная ставка', stress_shift: 'Сдвиг в стрессе',
  scheduled_recalculation: 'Расчёт графика на новую дату', other_schedule: 'Другие изменения и округление',
};

export const factorLabel = (key: string) => labels[key] ?? key;
export const productLabel = (key: string | null) => key === 'DEPOSIT' ? 'Депозиты' : key ?? '—';

export function factorAnalysisHash(portfolio: string, series: string, scenario: string, before: string, after: string) {
  return '#dnpv-factors?' + new URLSearchParams({ portfolio, series, scenario, before, after });
}
