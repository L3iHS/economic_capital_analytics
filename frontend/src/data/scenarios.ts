import { deriveOverview } from '../domain/analysis';
import type { AnalysisResult, FactorContribution, ResultCheck } from '../domain/types';

const metric = { id: 'npv-demo', name: 'NPV', unit: 'усл. ед.' };

const factorDefinitions = [
  { id: 'rates', name: 'Ставки', description: 'Условный вклад группы ставок в демонстрационном разложении. Ставки и правило расчёта банка пока не предоставлены.' },
  { id: 'composition', name: 'Состав', description: 'Условный вклад изменения состава. Детализация по новым и выбывшим договорам в этом примере отсутствует.' },
  { id: 'cashflow', name: 'Потоки', description: 'Условный вклад группы денежных потоков. Графики платежей и фактические наблюдения не использованы.' },
  { id: 'risk', name: 'Риск', description: 'Условный вклад группы риск-параметров. Это иллюстрация, а не подтверждённая оценка PD, LGD или EAD.' },
];

type Contributions = readonly [number, number, number, number];

function factors(values: Contributions): FactorContribution[] {
  return factorDefinitions.map((definition, index) => ({ ...definition, value: values[index]! }));
}

function withChecks(result: Omit<AnalysisResult, 'checks'>): AnalysisResult {
  const overview = deriveOverview({ ...result, checks: [] });
  const available = result.attribution.status === 'available';
  const checks: ResultCheck[] = [
    {
      id: 'data', label: 'Достаточность данных',
      status: available ? 'passed' : 'warning',
      detail: available
        ? 'В демонстрационном результате есть значения обоих периодов и заданные вклады. Реальный датасет ещё не получен.'
        : result.attribution.reason ?? 'Для атрибуции недостаточно данных.',
    },
    {
      id: 'balance', label: 'Баланс разложения',
      status: overview.balanceStatus === 'balanced' ? 'passed'
        : overview.balanceStatus === 'unbalanced' ? 'warning' : 'not-evaluated',
      detail: overview.balanceStatus === 'balanced'
        ? 'Изменение равно сумме вкладов и отдельного остатка в пределах численного допуска.'
        : overview.balanceStatus === 'unbalanced'
          ? 'Сумма вкладов и остатка не совпадает с изменением.'
          : 'Вклады или остаток неизвестны; баланс не проверен.',
    },
    { id: 'quality', label: 'Качество модели', status: 'not-evaluated', detail: 'Модель не обучалась; ошибка на отложенных периодах не измерена.' },
    { id: 'stability', label: 'Устойчивость вкладов', status: 'not-evaluated', detail: 'Чувствительность к выборке, периодам и методике не исследована.' },
    { id: 'interactions', label: 'Взаимодействия факторов', status: 'not-evaluated', detail: 'Совместные эффекты пар факторов в этом результате не оценены.' },
  ];
  return { ...result, checks };
}

function scenario(
  id: string,
  beforePeriod: string,
  afterPeriod: string,
  before: number | null,
  after: number | null,
  contributions: Contributions | null,
  residual: number | null,
  reason: string | null = null,
): AnalysisResult {
  return withChecks({
    id, metric: { ...metric },
    periods: {
      before: { id: `${id}-before`, label: beforePeriod },
      after: { id: `${id}-after`, label: afterPeriod },
    },
    values: { before, after },
    factors: contributions ? factors(contributions) : [],
    residual,
    attribution: {
      status: contributions ? 'available' : before !== null && after !== null ? 'insufficient-data' : 'unavailable',
      reason,
    },
    origin: { kind: 'demo', label: 'Демонстрационные данные' },
  });
}

/** Fixtures describe display states, not a trained or validated financial model. */
export const demoResults = {
  growth: scenario('growth', 'Январь', 'Февраль', 100, 115, [7, 5, 2, -3], 4),
  decline: scenario('decline', 'Февраль', 'Март', 115, 100, [-8, -5, -4, 3], -1),
  'near-zero': scenario('near-zero', 'Март', 'Апрель', 100, 100.00001, [3, -2, 1, -1.99999], 0),
  'large-residual': scenario('large-residual', 'Апрель', 'Май', 100, 120, [2, 1, 0, -1], 18),
  'insufficient-data': scenario('insufficient-data', 'Май', 'Июнь', 100, 115, null, null,
    'Итоги периодов известны, но данных для оценки вкладов факторов недостаточно.'),
  empty: scenario('empty', 'Июнь', 'Июль', null, null, null, null,
    'По выбранным периодам нет значений для сравнения.'),
} satisfies Record<string, AnalysisResult>;
