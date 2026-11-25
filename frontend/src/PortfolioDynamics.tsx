import { useEffect, useState } from 'react';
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

const archiveSize = 25;
const statuses = { running: 'Выполняется', failed: 'Ошибка', completed: 'Готов' };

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
  const runSeries = run?.summary?.history_series
    ?? (run?.parameters.input === 'uploaded' ? run.parameters.series : undefined);
  const hasHistory = Boolean(historyData?.series.some((item) => item.id === runSeries));
  const busy = run?.status === 'running' || Boolean(id && !run && !error);

  return <div className={p.layout}>
    <h1 className={s.title}>Динамика NPV</h1>
    {history.error && <LoadError error={history.error} retry={history.retry} />}
    {historyData && <PortfolioHistory key={`${profile ?? ''}:${id ?? ''}:${scenario ?? ''}`}
      history={historyData} portfolio={profile} run={run} initialScenario={scenario} busy={busy}
      onCompare={(id, selectedProfile, selectedScenario) => {
        setRequestedRun(id);
        const target = dynamicsHash(id, selectedProfile, selectedScenario);
        if (run?.id === id) document.getElementById('portfolio-comparison')?.focus();
        if (window.location.hash !== target) window.location.hash = target;
      }} />}
    {latest.error && <LoadError error={latest.error} retry={latest.retry} />}
    {error && <LoadError error={error} retry={retry} />}
    {!error && id && !run && <p role="status">Загрузка расчёта…</p>}
    {!id && !profile && latest.data && !historyData?.portfolios.length && <section className={p.panel}>
      <p>Загрузите два отчётных среза или подготовьте данные в генераторе, чтобы сравнить оценку портфеля по датам.</p>
      <a className={p.download} href="#portfolio">Открыть генератор портфеля</a>
    </section>}
    <PortfolioUpload key={profile} portfolio={profile} busy={busy} onStart={(newId, uploadedProfile) => {
      window.location.hash = dynamicsHash(newId, uploadedProfile);
    }} />
    {run && <div id="portfolio-comparison" className={p.layout} tabIndex={-1}>
      {run.status !== 'completed' && <CalculationStatus run={run} />}
      {run.status === 'completed' && run.summary && <PortfolioComparison
        key={`${run.id}:${scenario ?? ''}`} run={run} initialScenario={scenario} hasHistory={hasHistory} onOpenDeals={onOpenDeals} />}
    </div>}
    <RunArchive selected={id} revision={revision} />
  </div>;
}
