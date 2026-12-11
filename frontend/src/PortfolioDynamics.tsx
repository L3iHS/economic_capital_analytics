import { useEffect, useState } from 'react';
import { GitCompareArrows, Upload } from 'lucide-react';
import type { ReactNode } from 'react';
import type { AssistantSelection, ReportAssistantContext } from './data/assistant';
import { dynamicsHash, requestCase1, runPath } from './data/case1';
import type { PortfolioHistoryData, RecentRuns, Run } from './data/case1';
import { contextFromRun, scenarioForRun } from './data/portfolioContext';
import type { PortfolioContext } from './data/portfolioContext';
import { useCase1Resource } from './data/useCase1Resource';
import { displayCurveName } from './domain/portfolio';
import PortfolioComparison from './PortfolioComparison';
import type { ComparisonDates, OpenDeals } from './PortfolioComparison';
import PortfolioHistory from './PortfolioHistory';
import SelectField from './components/SelectField';
import { formatDate } from './domain/sensitivity';
import { LoadError } from './PortfolioTables';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

function CalculationStatus({ run }: { run: Run }) {
  if (run.status === 'failed') return <p className={p.panel} role="alert">
    Не удалось завершить расчёт. Попробуйте выбрать даты заново.
  </p>;
  const loadingCurves = run.phase === 'loading_curves';
  return <div className={p.panel} role="status">
    <label className={p.progress}>
      <span>{loadingCurves ? 'Загружаем кривые дисконтирования…'
        : `Рассчитано сделок: ${run.processed} из ${run.parameters.count}`}</span>
      <progress value={loadingCurves ? undefined : run.processed} max={Math.max(1, run.parameters.count)} />
    </label>
  </div>;
}

export default function PortfolioDynamics({ context, onContext, dataHref, generatorHref, onOpenDeals, reportAssistantContext }: {
  context: PortfolioContext; onContext: (next: PortfolioContext) => void;
  dataHref: string; generatorHref: string; onOpenDeals: OpenDeals;
  reportAssistantContext: ReportAssistantContext;
}) {
  const { run: runId, portfolio, scenario, series, before, after } = context;
  const [requested, setRequested] = useState<{ id: string; previous?: Run }>();
  const [selection, setSelection] = useState<{ scope: string; series: string }>();
  const [dateDraft, setDateDraft] = useState<{ scope: string; before: string; after: string }>();
  const [submitting, setSubmitting] = useState(false);
  const [compareError, setCompareError] = useState('');
  const [historySelection, setHistorySelection] = useState<AssistantSelection | null>(null);
  const latest = useCase1Resource<RecentRuns>(runId || portfolio ? null : '/api/case1/runs?limit=1');
  const id = runId ?? latest.data?.items[0]?.id;
  const path = id ? runPath(id) : null;
  const runResource = useCase1Resource<Run>(path);
  const { data, error, previous, retry } = runResource;
  const run = data ?? (previous?.path === path ? previous?.data : undefined);

  useEffect(() => {
    if (data?.status !== 'running') return;
    const timer = window.setTimeout(retry, 900);
    return () => window.clearTimeout(timer);
  }, [data, retry]);

  useEffect(() => {
    if (data && data.id === requested?.id && data.status === 'completed') {
      document.getElementById('portfolio-comparison')?.focus({ preventScroll: true });
    }
  }, [data, requested]);

  const profile = portfolio ?? (run?.parameters.input === 'uploaded' ? run.parameters.portfolio_id : undefined);
  const historyPath = '/api/case1/portfolio-history' + (profile ? `?portfolio_id=${encodeURIComponent(profile)}` : '');
  const revision = run && run.status !== 'running' ? run.id : undefined;
  const history = useCase1Resource<PortfolioHistoryData>(historyPath, revision);
  const historyData = history.data ?? (history.previous?.path === historyPath ? history.previous.data : undefined);
  const busy = submitting || run?.status === 'running' || Boolean(id && !run && !error);
  const visibleRun = run?.status === 'completed' && run.summary ? run
    : requested && requested.id === id ? requested.previous : undefined;
  const activeScenario = visibleRun ? scenarioForRun(visibleRun, scenario) : scenario;
  const scenarioLabel = activeScenario
    ? (visibleRun?.summary?.market?.scenarios ?? visibleRun?.summary?.curve_source?.scenarios)?.[activeScenario]
    : undefined;
  const runSeries = visibleRun ? contextFromRun(visibleRun).series : undefined;
  const sourceScope = JSON.stringify([profile, visibleRun?.id]);
  const historySeries = historyData?.series.find(({ id }) => id === (selection?.scope === sourceScope ? selection.series : undefined))
    ?? historyData?.series.find(({ id }) => id === (series ?? runSeries)) ?? historyData?.series[0];
  const points = historySeries?.points ?? [];
  const days = points.map(({ report_date }) => report_date);
  const draftScope = JSON.stringify([profile, historySeries?.id, visibleRun?.id]);
  const draft = dateDraft?.scope === draftScope ? dateDraft : undefined;
  const sameSeries = historySeries?.id === (series ?? runSeries);
  const first = draft?.before ?? (sameSeries ? before ?? visibleRun?.parameters.before_date : undefined)
    ?? points.at(-2)?.report_date ?? points[0]?.report_date ?? '';
  const second = draft?.after ?? (sameSeries ? after ?? visibleRun?.parameters.after_date : undefined)
    ?? points.at(-1)?.report_date ?? '';
  const firstPoint = points.find(({ report_date }) => report_date === first);
  const secondPoint = points.find(({ report_date }) => report_date === second);
  const datesChanged = Boolean(visibleRun && (first !== visibleRun.parameters.before_date || second !== visibleRun.parameters.after_date
    || historySeries?.id !== runSeries));
  const empty = !id && !profile && Boolean(latest.data) && historyData?.portfolios.length === 0;

  useEffect(() => {
    if (run?.status === 'completed') onContext(contextFromRun(run, activeScenario));
  }, [run, activeScenario, onContext]);

  useEffect(() => {
    reportAssistantContext(historySelection ?? {}, scenarioLabel && displayCurveName(scenarioLabel));
  }, [historySelection, scenarioLabel, reportAssistantContext]);

  const dates: ComparisonDates | undefined = historySeries && days.length > 0 ? {
    options: days,
    before: first,
    after: second,
    onChange: (side, value) => {
      setCompareError('');
      setDateDraft({ scope: draftScope, before: first, after: second, [side]: value });
    },
  } : undefined;

  async function compare() {
    if (!profile || !firstPoint || !secondPoint || first >= second || busy) return;
    setCompareError('');
    setSubmitting(true);
    try {
      const result = await requestCase1<{ id: string }>('/api/case1/runs/compare-snapshots', AbortSignal.timeout(15_000), {
        before: { run: firstPoint.run, period: firstPoint.period },
        after: { run: secondPoint.run, period: secondPoint.period },
      });
      setRequested({ id: result.id, previous: visibleRun });
      window.location.hash = dynamicsHash(result.id, profile, activeScenario);
    } catch {
      setCompareError('Не удалось сравнить даты. Попробуйте ещё раз.');
    } finally {
      setSubmitting(false);
    }
  }

  function renderHistory(fallback?: ReactNode, metric?: string) {
    return <>
      {history.error && <LoadError error={history.error} retry={history.retry} />}
      <PortfolioHistory history={historyData} portfolio={profile} series={historySeries} scenario={activeScenario}
        before={visibleRun?.parameters.before_date ?? first} after={visibleRun?.parameters.after_date ?? second}
        onAssistantHistory={setHistorySelection} fallback={fallback} metric={metric}
        onSeries={(series) => {
          setSelection({ scope: sourceScope, series });
          setCompareError('');
        }} />
    </>;
  }

  return <div className={layout.overviewLayout}>
    <div className={layout.pageHeader}>
      <h1 className={s.title}>Обзор портфеля</h1>
      {!empty && <div className={p.actions}>
        {dates && <button type="button" className={s.actionLink}
          data-ready={!busy && first < second && Boolean(firstPoint && secondPoint) && (!visibleRun || datesChanged)}
          disabled={busy || !firstPoint || !secondPoint || first >= second || (Boolean(visibleRun) && !datesChanged)}
          onClick={() => { void compare(); }}><GitCompareArrows size={15} aria-hidden="true" />
          {busy ? 'Сравниваем…' : 'Сравнить даты'}</button>}
        <a className={s.actionLink} href={dataHref}><Upload size={15} aria-hidden="true" />Загрузить срезы</a>
      </div>}
    </div>
    {latest.error && <LoadError error={latest.error} retry={latest.retry} />}
    {error && <LoadError error={error} retry={retry} />}
    {!error && id && !run && !visibleRun && <p role="status">Загрузка расчёта…</p>}
    {!id && !historyData && !history.error && !latest.error && <p role="status">Загрузка портфелей…</p>}
    {empty && <section className={p.panel}>
      <h2 className={s.sectionTitle}>Нет данных для сравнения</h2>
      <p>Загрузите два отчётных среза или создайте тестовый портфель.</p>
      <div className={p.actions}>
        <a className={s.actionLink} href={dataHref}><Upload size={15} aria-hidden="true" />Загрузить срезы</a>
        <a className={p.download} href={generatorHref}>Создать тестовый портфель</a>
      </div>
    </section>}
    {!visibleRun && dates && <div className={layout.datePair}>
      {(['before', 'after'] as const).map((side) => <label key={side}>Дата {side === 'before' ? 'A' : 'B'}
        <SelectField value={dates[side]} onValueChange={(value) => dates.onChange(side, value)}>
          {dates.options.map((day) => <option value={day} key={day}>{formatDate(day)}</option>)}
        </SelectField>
      </label>)}
    </div>}
    {dates && first >= second && <p className={layout.dateNotice} role="status">Дата A должна быть раньше даты B.</p>}
    {compareError && <p className={layout.dateNotice} role="alert">{compareError}</p>}
    {run && run.status !== 'completed' && <CalculationStatus run={run} />}
    {visibleRun ? <PortfolioComparison run={visibleRun} scenario={activeScenario ?? ''} dates={dates} busy={busy}
      onScenario={(next) => { if (!busy) onContext(contextFromRun(visibleRun, next)); }}
      renderHistory={renderHistory} onOpenDeals={onOpenDeals} /> : <>
      {renderHistory()}
    </>}
  </div>;
}
