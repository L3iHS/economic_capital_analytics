import { useEffect, useState } from 'react';
import { ArrowUpRight, Plus } from 'lucide-react';
import { dynamicsHash, runPath } from './data/case1';
import type { RecentRuns, Run } from './data/case1';
import { useCase1Resource } from './data/useCase1Resource';
import { formatDate } from './domain/sensitivity';
import { displayPortfolioName, reviewPortfolio } from './domain/portfolio';
import { LoadError } from './PortfolioTables';
import CurveEditor from './components/CurveEditor';
import { usePortfolioCurve } from './data/usePortfolioCurve';
import PortfolioUpload from './PortfolioUpload';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

const archiveSize = 25;
const statuses = { running: 'Выполняется', failed: 'Ошибка', completed: 'Готов' };

function RunArchive({ selected, revision }: { selected?: string; revision?: string }) {
  const [page, setPage] = useState(0);
  const path = `/api/case1/runs?limit=${archiveSize}&offset=${page * archiveSize}`;
  const { data, error, retry } = useCase1Resource<RecentRuns>(path, revision);
  return <section className={p.panel} aria-labelledby="run-archive">
    <h2 className={s.sectionTitle} id="run-archive">Сохранённые расчёты</h2>
    {error && <LoadError error={error} retry={retry} />}
    {!data && !error && <p role="status">Загрузка расчётов…</p>}
    {data?.items.length === 0 && <p>Сохранённых расчётов пока нет.</p>}
    {data && data.items.length > 0 && <div className={p.tableScroll} role="region" aria-label="Расчёты портфеля" tabIndex={0}>
      <table>
        <thead><tr><th scope="col">Портфель</th><th scope="col">Даты срезов</th>
          <th scope="col">Статус</th><th scope="col"><span className={s.srOnly}>Открыть расчёт</span></th></tr></thead>
        <tbody>{data.items.map(({ id, status, parameters }) => <tr key={id}>
          <th scope="row">{parameters.input === 'uploaded' ? displayPortfolioName(parameters.portfolio_id) : 'Синтетический портфель'}</th>
          <td><time dateTime={parameters.before_date}>{formatDate(parameters.before_date)}</time><br />
            <time dateTime={parameters.after_date}>{formatDate(parameters.after_date)}</time></td>
          <td>{statuses[status]}</td>
          <td><a href={dynamicsHash(id)} className={s.actionLink} title="Открыть расчёт" aria-current={id === selected ? 'true' : undefined}
            aria-label={`Открыть расчёт за ${formatDate(parameters.before_date)} — ${formatDate(parameters.after_date)}`}>
            <ArrowUpRight size={16} aria-hidden="true" /></a></td>
        </tr>)}</tbody>
      </table>
    </div>}
    {data && (page > 0 || data.has_more) && <div className={p.actions}>
      <button className={s.retryButton} disabled={page === 0} onClick={() => setPage(page - 1)}>Предыдущая страница</button>
      <button className={s.retryButton} disabled={!data.has_more} onClick={() => setPage(page + 1)}>Следующая страница</button>
    </div>}
  </section>;
}

export default function PortfolioData({ runId, portfolio, generatorHref, onOpenRun }: {
  runId?: string; portfolio?: string; generatorHref: string; onOpenRun: (id: string, portfolio: string) => void;
}) {
  const { data, previous, retry } = useCase1Resource<Run>(runId ? runPath(runId) : null);
  const run = data ?? (previous?.data?.id === runId ? previous?.data : undefined);
  const curve = usePortfolioCurve<'reference'>();
  const uploadPortfolio = portfolio && portfolio !== reviewPortfolio && /^[a-z0-9_-]+$/i.test(portfolio) ? portfolio : undefined;
  const busy = run?.status === 'running';
  useEffect(() => {
    if (!busy) return;
    const timer = window.setTimeout(retry, 1500);
    return () => window.clearTimeout(timer);
  }, [busy, data, retry]);

  return <div className={p.layout}>
    <div className={layout.pageHeader}>
      <h1 className={s.title}>Данные</h1>
      <a className={s.actionLink} href={generatorHref}><Plus size={15} aria-hidden="true" />Сгенерировать портфель</a>
    </div>
    <CurveEditor onSaved={curve.selectSaved} initialDate={run?.parameters.after_date} />
    <div className={layout.dataGrid}>
      <PortfolioUpload curve={curve} key={uploadPortfolio} portfolio={uploadPortfolio} busy={busy} onStart={onOpenRun} />
      <RunArchive selected={runId} revision={run?.status} />
    </div>
  </div>;
}
