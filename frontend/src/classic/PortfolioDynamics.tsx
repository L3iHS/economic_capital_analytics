import { useEffect, useState } from 'react';
import { Upload } from 'lucide-react';
import type { ReactNode } from 'react';
import type { AssistantSelection, ReportAssistantContext } from '../data/assistant';
import { dynamicsHash, runPath } from '../data/case1';
import type { PortfolioHistoryData, RecentRuns, Run } from '../data/case1';
import { contextFromRun, scenarioForRun } from '../data/portfolioContext';
import type { PortfolioContext } from '../data/portfolioContext';
import { useCase1Resource } from '../data/useCase1Resource';
import { displayCurveName } from '../domain/portfolio';
import PortfolioComparison from './PortfolioComparison';
import type { OpenDeals } from './PortfolioComparison';
import PortfolioHistory from './PortfolioHistory';
import { LoadError } from './PortfolioTables';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

function CalculationStatus({ run }: { run: Run }) {
  if (run.status === 'failed') return <p className={p.panel} role="alert">Расчёт завершился ошибкой. {run.error}</p>;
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
  const [requestedRun, setRequestedRun] = useState<string>();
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
    if (data && data.id === requestedRun && data.status !== 'running') {
      document.getElementById('portfolio-comparison')?.focus();
    }
  }, [data, requestedRun]);

  const profile = portfolio ?? (run?.parameters.input === 'uploaded' ? run.parameters.portfolio_id : undefined);
  const historyPath = '/api/case1/portfolio-history' + (profile ? `?portfolio_id=${encodeURIComponent(profile)}` : '');
  const revision = run && run.status !== 'running' ? run.id : undefined;
  const history = useCase1Resource<PortfolioHistoryData>(historyPath, revision);
  const historyData = history.data ?? (history.previous?.path === historyPath ? history.previous.data : undefined);
  const busy = run?.status === 'running' || Boolean(id && !run && !error);
  const complete = run?.status === 'completed' && Boolean(run.summary);
  const activeScenario = run && complete ? scenarioForRun(run, scenario) : scenario;
  const scenarioLabel = activeScenario
    ? (run?.summary?.market?.scenarios ?? run?.summary?.curve_source?.scenarios)?.[activeScenario]
    : undefined;
  const empty = !id && !profile && Boolean(latest.data) && historyData?.portfolios.length === 0;

  useEffect(() => {
    if (run) onContext(contextFromRun(run, activeScenario));
  }, [run, activeScenario, onContext]);

  useEffect(() => {
    reportAssistantContext(historySelection ?? {}, scenarioLabel && displayCurveName(scenarioLabel));
  }, [historySelection, scenarioLabel, reportAssistantContext]);

  function renderHistory(fallback?: ReactNode, metric?: string) {
    return <>
      {history.error && <LoadError error={history.error} retry={history.retry} />}
      <PortfolioHistory key={`${profile ?? ''}:${id ?? ''}:${activeScenario ?? ''}`}
        history={historyData} portfolio={profile} run={run} initialScenario={activeScenario}
        onAssistantHistory={setHistorySelection}
        initialSeries={series} initialBefore={before} initialAfter={after} busy={busy} fallback={fallback} metric={metric}
        onCompare={(comparison, selectedProfile, selectedScenario) => {
          setRequestedRun(comparison);
          const target = dynamicsHash(comparison, selectedProfile, selectedScenario);
          if (run?.id === comparison) document.getElementById('portfolio-comparison')?.focus();
          if (window.location.hash !== target) window.location.hash = target;
        }} />
    </>;
  }

  return <div className={p.layout}>
    <div className={layout.pageHeader}>
      <h1 className={s.title}>Обзор портфеля</h1>
      {!empty && <a className={s.actionLink} href={dataHref}><Upload size={15} aria-hidden="true" />Загрузить срезы</a>}
    </div>
    {latest.error && <LoadError error={latest.error} retry={latest.retry} />}
    {error && <LoadError error={error} retry={retry} />}
    {!error && id && !run && <p role="status">Загрузка расчёта…</p>}
    {!id && !historyData && !history.error && !latest.error && <p role="status">Загрузка портфелей…</p>}
    {empty && <section className={p.panel}>
      <h2 className={s.sectionTitle}>Нет данных для сравнения</h2>
      <p>Загрузите два отчётных среза или создайте тестовый портфель.</p>
      <div className={p.actions}>
        <a className={s.actionLink} href={dataHref}><Upload size={15} aria-hidden="true" />Загрузить срезы</a>
        <a className={p.download} href={generatorHref}>Создать тестовый портфель</a>
      </div>
    </section>}
    {run && complete ? <PortfolioComparison run={run} scenario={activeScenario ?? ''}
      onScenario={(next) => onContext(contextFromRun(run, next))}
      renderHistory={renderHistory} onOpenDeals={onOpenDeals} /> : <>
      {run && run.status !== 'completed' && <div id="portfolio-comparison" tabIndex={-1}><CalculationStatus run={run} /></div>}
      {renderHistory()}
    </>}
  </div>;
}
