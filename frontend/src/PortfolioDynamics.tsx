import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { dynamicsHash, runPath } from './data/case1';
import type { PortfolioHistoryData, RecentRuns, Run } from './data/case1';
import { useCase1Resource } from './data/useCase1Resource';
import { formatDate } from './domain/sensitivity';
import PortfolioComparison from './PortfolioComparison';
import type { OpenDeals } from './PortfolioComparison';
import PortfolioHistory from './PortfolioHistory';
import { LoadError } from './PortfolioTables';
import PortfolioUpload from './PortfolioUpload';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

const archiveSize = 25;
const statuses = { running: 'Выполняется', failed: 'Ошибка', completed: 'Готов' };
const resultSections = [
  ['portfolio-effects', 'Причины'], ['portfolio-payments', 'Платежи'], ['portfolio-deal-preview', 'Сделки'],
] as const;

function openUpload() {
  const panel = document.querySelector<HTMLDetailsElement>('#portfolio-upload');
  if (!panel) return;
  panel.open = true;
  panel.querySelector('summary')?.focus();
  panel.scrollIntoView({ block: 'start' });
}

function SectionNavigation({ history, result }: { history: boolean; result: boolean }) {
  const sections: (readonly [string, string])[] = [];
  if (history) sections.push(['portfolio-history', 'История']);
  if (result) sections.push(...resultSections);
  sections.push(['portfolio-data', 'Данные']);
  return <nav className={layout.sectionNav} aria-label="Витрины портфеля">
    {sections.map(([id, label]) => <button key={id} type="button" onClick={() => {
      const target = document.getElementById(id);
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: 'start' });
    }}>{label}</button>)}
  </nav>;
}

function RunArchive({ selected, revision }: { selected?: string; revision?: string }) {
  const [page, setPage] = useState(0);
  const path = `/api/case1/runs?limit=${archiveSize}&offset=${page * archiveSize}`;
  const { data, error, retry } = useCase1Resource<RecentRuns>(path, revision);
  return <details className={p.panel}>
    <summary className={p.sectionToggle}>Сохранённые расчёты</summary>
    {error && <LoadError error={error} retry={retry} />}
    {!data && !error && <p role="status">Загрузка расчётов…</p>}
    {data?.items.length === 0 && <p>Сохранённых расчётов пока нет.</p>}
    {data && data.items.length > 0 && <div className={p.tableScroll} role="region" aria-label="Расчёты портфеля" tabIndex={0}>
      <table>
        <thead><tr><th scope="col">Источник</th><th scope="col">Первая дата</th>
          <th scope="col">Вторая дата</th><th scope="col">Статус</th><th scope="col">Расчёт</th></tr></thead>
        <tbody>{data.items.map(({ id, status, parameters }) => <tr key={id}>
          <th scope="row">{parameters.input === 'uploaded' ? parameters.portfolio_id ?? 'Загруженные срезы' : 'Генератор'}</th>
          <td>{formatDate(parameters.before_date)}</td>
          <td>{formatDate(parameters.after_date)}</td>
          <td>{statuses[status]}</td>
          <td><a href={dynamicsHash(id)} className={p.download} aria-current={id === selected ? 'true' : undefined}
            aria-label={`Открыть расчёт ${id.slice(0, 8)}`}>{id.slice(0, 8)}</a></td>
        </tr>)}</tbody>
      </table>
    </div>}
    {data && (page > 0 || data.has_more) && <div className={p.actions}>
      <button className={s.retryButton} disabled={page === 0} onClick={() => setPage(page - 1)}>Предыдущая страница</button>
      <button className={s.retryButton} disabled={!data.has_more} onClick={() => setPage(page + 1)}>Следующая страница</button>
    </div>}
  </details>;
}

function CalculationStatus({ run }: { run: Run }) {
  if (run.status === 'failed') return <p className={p.panel} role="alert">Расчёт завершился ошибкой. {run.error}</p>;
  const loadingCurves = run.phase === 'loading_curves';
  return <div className={p.panel} role="status">
    <label className={p.progress}>
      <span>{loadingCurves ? 'Загружаем кривые команды 2…'
        : `Рассчитано сделок: ${run.processed} из ${run.parameters.count}`}</span>
      <progress value={loadingCurves ? undefined : run.processed} max={Math.max(1, run.parameters.count)} />
    </label>
  </div>;
}

export default function PortfolioDynamics({ runId, portfolio, scenario, onOpenDeals }: {
  runId?: string; portfolio?: string; scenario?: string; onOpenDeals: OpenDeals;
}) {
  const [requestedRun, setRequestedRun] = useState<string>();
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
  const empty = !id && !profile && Boolean(latest.data) && historyData?.portfolios.length === 0;
  const navigation = <SectionNavigation history={complete || Boolean(historyData?.portfolios.length)} result={complete} />;

  function renderHistory(fallback?: ReactNode) {
    return <>
      {history.error && <LoadError error={history.error} retry={history.retry} />}
      <PortfolioHistory key={`${profile ?? ''}:${id ?? ''}:${scenario ?? ''}`}
        history={historyData} portfolio={profile} run={run} initialScenario={scenario} busy={busy} fallback={fallback}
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
      <h1 className={s.title}>Динамика портфеля</h1>
      {!empty && <button type="button" className={s.retryButton} onClick={openUpload}>Загрузить срезы</button>}
    </div>
    {latest.error && <LoadError error={latest.error} retry={latest.retry} />}
    {error && <LoadError error={error} retry={retry} />}
    {!error && id && !run && <p role="status">Загрузка расчёта…</p>}
    {!id && !historyData && !history.error && !latest.error && <p role="status">Загрузка портфелей…</p>}
    {empty && <section className={p.panel}>
      <h2 className={s.sectionTitle}>Нет данных для сравнения</h2>
      <p>Загрузите два отчётных среза или подготовьте данные в генераторе, чтобы сравнить оценку портфеля по датам.</p>
      <div className={p.actions}>
        <button type="button" className={p.submit} onClick={openUpload}>Загрузить срезы</button>
        <a className={p.download} href="#portfolio">Открыть генератор</a>
      </div>
    </section>}
    {run && complete ? <PortfolioComparison key={`${run.id}:${scenario ?? ''}`} run={run} initialScenario={scenario}
      renderHistory={renderHistory} navigation={navigation} onOpenDeals={onOpenDeals} /> : <>
      {run && run.status !== 'completed' && <div id="portfolio-comparison" tabIndex={-1}><CalculationStatus run={run} /></div>}
      {navigation}
      {renderHistory()}
    </>}
    <section className={layout.dataSection} aria-labelledby="portfolio-data">
      <h2 className={s.sectionTitle} id="portfolio-data" tabIndex={-1}>Данные и расчёты</h2>
      <PortfolioUpload key={profile} portfolio={profile} busy={busy} onStart={(newId, uploadedProfile) => {
        setRequestedRun(newId);
        window.location.hash = dynamicsHash(newId, uploadedProfile);
      }} />
      <RunArchive selected={id} revision={revision} />
    </section>
  </div>;
}
