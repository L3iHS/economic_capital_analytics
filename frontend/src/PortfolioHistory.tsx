import { lazy, Suspense, useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import type { ReportAssistantContext } from './data/assistant';
import { dynamicsHash, requestCase1 } from './data/case1';
import { workspaceHash } from './data/portfolioContext';
import type { HistorySeries, PortfolioHistoryData, Run } from './data/case1';
import { case1Error } from './data/useCase1Resource';
import { currencyAmount } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

const HistoryChart = lazy(() => import('./components/PortfolioHistoryChart'));

function seriesLabel(series: HistorySeries) {
  return series.scenario_version ? `MOEX · ${series.scenario_version}`
    : `Контрольные кривые Excel · ${series.id.slice(-8)}`;
}

type OpenComparison = (id: string, portfolio: string, scenario: string) => void;

function SeriesHistory({
  series, portfolio, comparison, firstDate, secondDate, initialScenario, busy, filters, onCompare, onAssistantHistory,
}: {
  series: HistorySeries; portfolio: string; firstDate?: string; secondDate?: string; initialScenario?: string; busy: boolean;
  filters: ReactNode; comparison?: Run;
  onCompare: OpenComparison;
  onAssistantHistory: ReportAssistantContext;
}) {
  const { points } = series;
  const scenarios = Object.entries(series.scenarios).filter(([id]) => points.some((point) => point.stresses[id] !== undefined));
  const [scenario, setScenario] = useState(scenarios.some(([id]) => id === initialScenario) ? initialScenario! : '');
  const [firstChoice, setFirst] = useState<string>();
  const [secondChoice, setSecond] = useState<string>();
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const before = points.find((point) => point.report_date === (firstChoice ?? firstDate))
    ?? points.at(-2) ?? points[0];
  const after = points.find((point) => point.report_date === (secondChoice ?? secondDate))
    ?? points.at(-1);
  const first = before?.report_date ?? '';
  const second = after?.report_date ?? '';
  const matchingRun = comparison && first === comparison.parameters.before_date && second === comparison.parameters.after_date
    ? comparison.id : undefined;
  const metric = scenario ? 'dNPV' : 'PV будущих потоков';
  useEffect(() => {
    onAssistantHistory({
      history_series_id: series.id, history_scenario: scenario || 'base',
      history_before: first || undefined, history_after: second || undefined,
    });
    return () => onAssistantHistory(null);
  }, [series.id, scenario, first, second, onAssistantHistory]);
  const dates = new Map(points.map((point) => [point.report_date, point]));
  const values = [...dates.keys(), ...series.missing_dates].sort().map((date) => {
    const point = dates.get(date);
    return {
      date, point, value: (scenario ? point?.stresses[scenario] : point?.base) ?? null,
      selected: Boolean(point && (point === before || point === after)),
    };
  });

  async function compare() {
    if (!before || !after || first >= second) return;
    setError('');
    setSubmitting(true);
    try {
      const result = await requestCase1<{ id: string }>('/api/case1/runs/compare-snapshots', AbortSignal.timeout(15_000), {
        before: { run: before.run, period: before.period },
        after: { run: after.run, period: after.period },
      });
      onCompare(result.id, portfolio, scenario);
    } catch (reason) {
      setError(case1Error(reason));
    } finally {
      setSubmitting(false);
    }
  }

  return <>
    <div className={layout.historyGrid}>
      <div className={layout.historyVisual}>
        <h3 className={layout.chartTitle}>{scenario ? `dNPV · ${series.scenarios[scenario]}` : metric}</h3>
        <div className={p.historyChart}>
          <Suspense fallback={<p role="status">Загрузка графика…</p>}>
            <HistoryChart points={values} metric={metric} currency={series.currency} />
          </Suspense>
        </div>
      </div>
      <form className={layout.historyControls} onSubmit={(event) => { event.preventDefault(); void compare(); }}>
        {filters}
        <div className={p.fieldsRow}>
          <label>Показатель на графике
            <select aria-label="Показатель на графике" value={scenario} onChange={(event) => setScenario(event.target.value)}>
              <option value="">PV будущих потоков, база</option>
              {scenarios.map(([id, label]) => <option key={id} value={id}>dNPV · {label}</option>)}
            </select>
          </label>
        </div>
        <div className={`${p.fieldsRow} ${layout.historyDates}`}>
          <label>Первая дата
            <select aria-label="Первая дата" value={first} onChange={(event) => { setFirst(event.target.value); setError(''); }}>
              {points.map(({ report_date: day }) => <option key={day} value={day}>{formatDate(day)}</option>)}
            </select>
          </label>
          <label>Вторая дата
            <select aria-label="Вторая дата" value={second} onChange={(event) => { setSecond(event.target.value); setError(''); }}>
              {points.map(({ report_date: day }) => <option key={day} value={day}>{formatDate(day)}</option>)}
            </select>
          </label>
        </div>
        <div className={p.actions}>
          <button className={p.submit} disabled={busy || submitting || first >= second}>
            {submitting ? 'Запускаем сравнение…' : 'Сравнить даты'}
          </button>
          {scenario && first < second && <a className={p.download}
            href={workspaceHash('dnpv-factors', {
              run: matchingRun, portfolio, series: series.id, scenario, before: first, after: second,
            })}>Объяснить изменение dNPV</a>}
        </div>
        {first >= second && <p className={layout.context}>Выберите вторую дату позже первой.</p>}
        {error && <p role="alert">{error}</p>}
      </form>
    </div>
    <details>
      <summary className={p.sectionToggle}>Оценки по датам</summary>
      <div className={p.tableScroll} role="region" aria-label="Оценки по отчётным датам" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Отчётная дата</th><th scope="col">{metric}</th>
            <th scope="col">Дата кривых</th><th scope="col">Версия среза</th></tr></thead>
          <tbody>{values.map(({ point, date, value }) => <tr key={date}>
            <th scope="row">{formatDate(date)}</th>
            <td>{value === null ? 'Нет оценки' : currencyAmount(value, series.currency)}</td>
            <td>{point ? formatDate(point.curve_date) : '—'}</td>
            <td>{point ? <a className={p.download} href={dynamicsHash(point.run, portfolio, scenario)}
              aria-label={`Открыть расчёт среза на ${formatDate(date)}`}>{point.run.slice(0, 8)}</a> : '—'}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>
  </>;
}

export default function PortfolioHistory({
  history, portfolio, run, initialScenario, initialSeries, initialBefore, initialAfter, busy, fallback, metric, onCompare,
  onAssistantHistory,
}: {
  history?: PortfolioHistoryData; portfolio?: string; run?: Run; initialScenario?: string; busy: boolean;
  fallback?: ReactNode; metric?: string; initialSeries?: string; initialBefore?: string; initialAfter?: string;
  onCompare: OpenComparison;
  onAssistantHistory: ReportAssistantContext;
}) {
  const [seriesId, setSeriesId] = useState('');
  const runSeries = run?.summary?.history_series
    ?? (run?.parameters.input === 'uploaded' ? run.parameters.series : undefined);
  const series = history?.series.find(({ id }) => id === seriesId)
    ?? history?.series.find((item) => item.id === (initialSeries ?? runSeries))
    ?? history?.series[0];
  const available = history?.portfolios ?? [];
  const portfolios = portfolio && history && !available.includes(portfolio) ? [...available, portfolio] : available;
  const hasSeries = Boolean(series && portfolio);
  if (!portfolios.length && !fallback) return null;
  const filters = portfolios.length > 0 && <div className={p.fieldsRow}>
      <label>Портфель
        <select aria-label="Портфель" value={portfolio ?? ''} onChange={(event) => {
          window.location.hash = dynamicsHash(undefined, event.target.value);
        }}>
          <option value="" disabled>Выберите портфель</option>
          {portfolios.map((id) => <option key={id} value={id}>{id}</option>)}
        </select>
      </label>
      {series && <label>Кривые и сценарии
        <select value={series.id} onChange={(event) => setSeriesId(event.target.value)}>
          {history?.series.map((item) => <option key={item.id} value={item.id}>{seriesLabel(item)}</option>)}
        </select>
      </label>}
    </div>;
  return <section className={p.panel} aria-labelledby="portfolio-history">
    <h2 id="portfolio-history" tabIndex={-1} className={s.sectionTitle}>
      {hasSeries || !fallback ? 'История и сравнение дат' : 'Сравнение двух дат'}
    </h2>
    {series && portfolio ? <SeriesHistory key={series.id} series={series} portfolio={portfolio} filters={filters}
      onAssistantHistory={onAssistantHistory}
      comparison={series.id === runSeries && run?.status === 'completed' ? run : undefined}
      firstDate={series.id === (initialSeries ?? runSeries) ? initialBefore ?? run?.parameters.before_date : undefined}
      secondDate={series.id === (initialSeries ?? runSeries) ? initialAfter ?? run?.parameters.after_date : undefined}
      initialScenario={initialScenario}
      busy={busy} onCompare={onCompare} /> : <div className={fallback && portfolios.length ? layout.historyGrid : layout.historyControls}>
      {portfolios.length > 0 && <div className={layout.historyControls}>
        {filters}
        {portfolio && !series && <p className={layout.context}>Для этого портфеля пока нет рассчитанной истории.</p>}
      </div>}
      {fallback && <div className={layout.historyVisual}>
        <h3 className={layout.chartTitle}>{metric === 'dNPV' ? 'dNPV на отчётные даты' : 'PV будущих потоков'}</h3>
        {fallback}
      </div>}
    </div>}
  </section>;
}
