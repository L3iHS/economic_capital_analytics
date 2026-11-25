import { Component, lazy, Suspense, useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { loadDemoResult, scenarioOptions } from './data/demo';
import { deriveOverview, factorShare, formatSigned, formatValue } from './domain/analysis';
import type { AnalysisResult, FactorContribution } from './domain/types';
import s from './App.module.css';

const WaterfallChart = lazy(() => import('./components/WaterfallChart'));
const DealSensitivityPage = lazy(() => import('./DealSensitivity'));
const SyntheticPortfolio = lazy(() => import('./SyntheticPortfolio'));
const PortfolioDeals = lazy(() => import('./PortfolioDeals'));
type Page = 'overview' | 'interactions' | 'checks' | 'deal' | 'portfolio' | 'portfolio-deals';
type Resource =
  | { status: 'loading' }
  | { status: 'ready'; result: AnalysisResult }
  | { status: 'error'; message: string };

const pages: { id: Page; label: string; title: string }[] = [
  { id: 'overview', label: 'Обзор', title: 'Изменение' },
  { id: 'interactions', label: 'Взаимодействия', title: 'Взаимодействия факторов' },
  { id: 'checks', label: 'Проверки', title: 'Проверки результата' },
  { id: 'deal', label: 'Сделка: факторы', title: 'Чувствительность PV сделки' },
  { id: 'portfolio', label: 'Синтетический портфель', title: 'Синтетический портфель' },
  { id: 'portfolio-deals', label: 'Сделки портфеля', title: 'Сделки портфеля' },
];

function pageFromHash(): Page {
  const id = window.location.hash.slice(1).split('?')[0];
  return pages.some((item) => item.id === id) ? id as Page : 'overview';
}

class ChartBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed
      ? <EmptyState title="График недоступен" description="Числовые значения доступны в таблице вкладов." />
      : this.props.children;
  }
}

function EmptyState({ title, description }: { title: string; description: string }) {
  return <div className={s.emptyState}>
    <h3 className={s.emptyTitle}>{title}</h3>
    <p className={s.emptyDescription}>{description}</p>
  </div>;
}

function briefAnalysis(result: AnalysisResult) {
  const overview = deriveOverview(result);
  if (overview.factorTotal === null) return [
    result.attribution.reason ?? 'Нет данных для разложения изменения.',
    'Вклады факторов и остаток не оценены.',
  ];
  const dominant = overview.delta !== null && overview.delta < 0
    ? overview.largestNegative ?? overview.largestPositive
    : overview.largestPositive ?? overview.largestNegative;
  return [
    overview.nearZero ? 'Положительные и отрицательные вклады почти компенсируют друг друга.'
      : dominant ? `${dominant.name}: наибольший ${dominant.value < 0 ? 'отрицательный' : 'положительный'} вклад, ${formatSigned(dominant.value)}.`
        : 'Вклады факторов равны нулю.',
    `Сумма вкладов ${formatSigned(overview.factorTotal)}; остаток ${formatSigned(result.residual)} ${result.metric.unit}${result.metric.unit.endsWith('.') ? '' : '.'}`,
  ];
}

function Metrics({ result }: { result: AnalysisResult }) {
  const overview = deriveOverview(result);
  const metrics = [
    { label: result.periods.before.label, value: formatValue(result.values.before), change: false },
    { label: result.periods.after.label, value: formatValue(result.values.after), change: false },
    { label: 'Изменение', value: formatSigned(overview.delta), change: true },
  ];
  return <section className={s.summaryRow} aria-label="Показатели и краткий анализ">
    <div className={s.metrics}>
      {metrics.map((metric) => <div key={metric.label} className={s.metric} data-change={metric.change}>
        <span className={s.metricLabel}>{metric.label}</span>
        <div className={s.metricValue} data-compact={metric.value.length > 7}>
          <span>{metric.value}</span>
          <span className={s.unit}>{result.metric.unit}</span>
        </div>
      </div>)}
    </div>
    <div className={s.analysis}>
      <h2 className={s.sectionTitle}>Краткий анализ</h2>
      <p className={s.analysisText}>{briefAnalysis(result).map((line, index) =>
        <span key={line}>{index > 0 && <br />}{line}</span>)}</p>
    </div>
  </section>;
}

function FactorTable({ result, selectedKey, onSelect }: {
  result: AnalysisResult;
  selectedKey: string | null;
  onSelect: (key: string) => void;
}) {
  const overview = deriveOverview(result);
  const attributed = overview.factorTotal !== null;
  const rows = attributed ? [
    ...result.factors.map((factor) => ({ ...factor, key: `factor:${factor.id}` })),
    { id: 'residual', key: 'residual', name: 'Остаток', value: result.residual },
  ] : [];
  const share = (value: number | null) => {
    const percentage = overview.sharesAvailable ? factorShare(value, overview.delta, overview.scale) : null;
    return percentage === null ? '—' : `${Math.round(percentage)}%`;
  };
  return <>
    <table className={s.factorTable}>
      <caption className={s.srOnly}>Вклады в изменение {result.metric.name}, {result.metric.unit}</caption>
      <thead><tr><th scope="col">Фактор</th><th scope="col">Вклад, {result.metric.unit}</th><th scope="col">Доля</th></tr></thead>
      <tbody>
        {rows.map((row) => <tr key={row.key} className={selectedKey === row.key ? s.rowSelected : undefined}
          data-kind={row.key === 'residual' ? 'residual' : row.value === 0 ? 'neutral' : row.value !== null && row.value < 0 ? 'negative' : 'positive'}>
          <td><button className={s.factorButton} data-factor-key={row.key} aria-pressed={selectedKey === row.key}
            aria-controls="factor-details" disabled={row.value === null} onClick={() => onSelect(row.key)}>
              <span className={s.factorMarker} aria-hidden="true" />{row.name}
            </button></td>
          <td>{formatSigned(row.value)}</td><td>{share(row.value)}</td>
        </tr>)}
        {!attributed && <tr><td colSpan={3}>Разложение недоступно</td></tr>}
        <tr className={s.rowTotal}><td>{!attributed || overview.balanceStatus === 'unbalanced' ? 'Изменение' : 'Итого'}</td>
          <td>{formatSigned(overview.delta)}</td><td>{overview.sharesAvailable ? '100%' : '—'}</td></tr>
      </tbody>
    </table>
    {overview.nearZero && <p className={s.notice}>Изменение близко к нулю. Доли скрыты; показаны абсолютные вклады.</p>}
    {overview.balanceStatus === 'unbalanced' && <p className={s.notice}>Сумма вкладов и остатка не совпадает с изменением.</p>}
    {overview.residualShare !== null && Math.abs(overview.residualShare) > 50 &&
      <p className={s.notice}>Остаток составляет {Math.round(overview.residualShare)}% изменения. Его причины требуют отдельного исследования.</p>}
    <p className={s.statusLine}>Устойчивость не оценена</p>
  </>;
}

function FactorDetails({ result, selectedKey, onClose }: {
  result: AnalysisResult; selectedKey: string | null; onClose: () => void;
}) {
  let factor: FactorContribution | undefined;
  if (selectedKey === 'residual' && result.residual !== null) factor = {
    id: 'residual', name: 'Остаток', value: result.residual,
    description: 'Часть фактического изменения, не распределённая между представленными факторами. Остаток учитывается в сумме один раз.',
  };
  else factor = result.factors.find((item) => `factor:${item.id}` === selectedKey);
  if (!factor) return <div id="factor-details" />;
  const overview = deriveOverview(result);
  const share = factorShare(factor.value, overview.delta, overview.scale);
  return <section id="factor-details" className={s.factorDetail} aria-label="Детали выбранного фактора" aria-live="polite">
    <div><span className={s.detailLabel}>Выбранный фактор</span><h3 className={s.detailTitle}>{factor.name}</h3></div>
    <div><span className={s.detailLabel}>Вклад</span><span className={s.detailValue}>{formatSigned(factor.value)} {result.metric.unit}</span></div>
    <div><span className={s.detailLabel}>Доля изменения</span><span className={s.detailValue}>{share === null ? '—' : `${Math.round(share)}%`}</span></div>
    <p className={s.detailDescription}>{factor.description}</p>
    <button className={s.dismissButton} onClick={onClose}>Снять выбор</button>
  </section>;
}

function Overview({ result, selectedKey, onSelect, onClose }: {
  result: AnalysisResult; selectedKey: string | null; onSelect: (key: string) => void; onClose: () => void;
}) {
  const overview = deriveOverview(result);
  return <>
    <div className={s.workspace}>
      <section className={s.chartPanel} aria-labelledby="chart-title">
        <div className={s.panelHeader}>
          <h2 className={s.panelTitle} id="chart-title">Вклад в изменение</h2>
          <span className={s.panelUnit}>{result.metric.unit}</span>
        </div>
        <ul className={s.chartLegend} aria-label="Обозначения вкладов">
          <li data-kind="positive">Положительный</li>
          <li data-kind="negative">Отрицательный</li>
          <li data-kind="residual">Остаток</li>
        </ul>
        <div className={s.chartFrame}>
          {overview.balanceStatus === 'balanced' ? <ChartBoundary key={result.id}>
            <Suspense fallback={<div className={s.loading} role="status">Загрузка графика…</div>}>
              <WaterfallChart result={result} selectedKey={selectedKey} onSelect={onSelect} />
            </Suspense>
          </ChartBoundary> : <EmptyState title="Разложение недоступно" description={
            result.attribution.reason ?? 'Для графика требуется согласованное разложение изменения и известный остаток.'} />}
        </div>
      </section>
      <section className={s.tablePanel} aria-labelledby="table-title">
        <div className={s.panelHeader}>
          <h2 className={s.panelTitle} id="table-title">Вклад факторов</h2>
        </div>
        <p className={s.tableHint}>{overview.factorTotal !== null ? 'Выберите фактор для деталей' : 'Вклады не оценены'}</p>
        <FactorTable result={result} selectedKey={selectedKey} onSelect={onSelect} />
      </section>
    </div>
    <FactorDetails result={result} selectedKey={selectedKey} onClose={onClose} />
  </>;
}

function Checks({ result }: { result: AnalysisResult }) {
  const overview = deriveOverview(result);
  const labels = { passed: 'Пройдено', warning: 'Внимание', 'not-evaluated': 'Не оценено' };
  return <section aria-label="Проверки сравнения">
    <div className={s.sectionHeader}>
      <h2 className={s.sectionTitle}>Согласованность и качество</h2>
    </div>
    {overview.accountedChange !== null && <p className={s.scenarioDescription}>
      Баланс: {formatValue(overview.delta)} = {formatValue(overview.factorTotal)} + ({formatSigned(result.residual)}) {result.metric.unit}
    </p>}
    <div className={s.checksGrid}>
      {result.checks.map((check) => <div className={s.checkItem} key={check.id}>
        <span className={s.checkStatus}>{labels[check.status]}</span>
        <div><h3 className={s.detailTitle}>{check.label}</h3><p className={s.checkMeta}>{check.detail}</p></div>
      </div>)}
    </div>
  </section>;
}

export default function App() {
  const [page, setPageState] = useState<Page>(pageFromHash);
  const [scenarioId, setScenarioId] = useState('growth');
  const [retryCount, setRetryCount] = useState(0);
  const [resource, setResource] = useState<Resource>({ status: 'loading' });
  const [selectedKey, setSelectedKey] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    loadDemoResult(scenarioId, controller.signal).then((result) => {
      if (!controller.signal.aborted) setResource({ status: 'ready', result });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setResource({
        status: 'error', message: error instanceof Error ? error.message : 'Не удалось загрузить сравнение.',
      });
    });
    return () => controller.abort();
  }, [scenarioId, retryCount]);

  const result = resource.status === 'ready' ? resource.result : null;
  const activePage = pages.find((item) => item.id === page)!;
  const title = page === 'overview' ? `Изменение ${result?.metric.name ?? 'NPV'}` : activePage.title;
  function changeScenario(id: string) {
    setSelectedKey(null);
    setResource({ status: 'loading' });
    if (id === scenarioId) setRetryCount((count) => count + 1);
    else setScenarioId(id);
  }
  function setPage(next: Page) {
    if (next === page) return;
    setPageState(next);
    window.history.replaceState(null, '', `#${next}`);
  }
  function openPortfolioDeals(runId: string, scenario: string, dealId?: string) {
    const params = new URLSearchParams({ run: runId, scenario });
    if (dealId) params.set('deal', dealId);
    window.history.replaceState(null, '', `#portfolio-deals?${params}`);
    setPageState('portfolio-deals');
  }
  function selectFactor(key: string) { setSelectedKey((current) => current === key ? null : key); }
  function clearSelection() {
    setSelectedKey(null);
    if (selectedKey) document.querySelector<HTMLButtonElement>(`button[data-factor-key="${CSS.escape(selectedKey)}"]`)?.focus();
  }

  return <div className={s.app}>
    <header className={s.header}>
      <a href="#overview" className={s.brand} onClick={(event) => { event.preventDefault(); setPage('overview'); }}>Economic Capital</a>
      <nav className={s.nav} aria-label="Основная навигация">
        {pages.map((item) => <button key={item.id} className={`${s.navButton} ${page === item.id ? s.navActive : ''}`}
          aria-current={page === item.id ? 'page' : undefined} onClick={() => setPage(item.id)}>{item.label}</button>)}
      </nav>
      <span className={s.demoTag}>{page === 'deal' ? 'Анализ одной сделки' : 'Синтетические данные'}</span>
    </header>
    {page === 'deal' || page === 'portfolio' || page === 'portfolio-deals' ? <main className={s.main} id="dashboard-content">
      <Suspense fallback={<div className={s.loading} role="status">Загрузка расчёта…</div>}>
        {page === 'deal' && <DealSensitivityPage />}
        {page === 'portfolio' && <SyntheticPortfolio onOpenDeals={openPortfolioDeals} />}
        {page === 'portfolio-deals' && <PortfolioDeals onPortfolio={() => setPage('portfolio')} />}
      </Suspense>
    </main> : <main className={s.main} id="dashboard-content" aria-busy={resource.status === 'loading'}>
      <div className={s.titleRow}>
        <h1 className={s.title}>{title}</h1>
        <label className={s.selectorLabel}>
          <span>Сравнение периодов</span>
          <select className={s.periodSelect} value={scenarioId} onChange={(event) => changeScenario(event.target.value)}>
            {scenarioOptions.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
          </select>
        </label>
      </div>
      <div className={s.liveRegion} role="status" aria-live="polite">
        {resource.status === 'loading' ? 'Загрузка сравнения' : result ? `Сравнение ${result.periods.before.label} — ${result.periods.after.label} загружено` : 'Ошибка загрузки'}
      </div>
      {resource.status === 'loading' && <div className={s.loading}><p>Загрузка сравнения…</p></div>}
      {resource.status === 'error' && <div className={s.errorState} role="alert">
        <h2 className={s.emptyTitle}>Не удалось загрузить сравнение</h2>
        <p className={s.emptyDescription}>{resource.message}</p>
        <p className={s.emptyDescription}>Выберите другое сравнение или повторите загрузку.</p>
        <button className={s.retryButton} onClick={() => changeScenario(scenarioId)}>Повторить</button>
      </div>}
      {result && <>
        <Metrics result={result} />
        {page === 'overview' && <Overview result={result} selectedKey={selectedKey} onSelect={selectFactor} onClose={clearSelection} />}
        {page === 'interactions' && <section className={s.workspace} style={{ display: 'block' }}>
          <EmptyState title="Взаимодействия пока не оценены" description="Совместные эффекты пар факторов не оценены. Для их оценки нужен отдельный расчёт с подходящими данными." />
          <p className={s.notice}>Суммирование отдельных вкладов не заменяет оценку взаимодействий. Этот результат не содержит подтверждённых парных эффектов.</p>
        </section>}
        {page === 'checks' && <Checks result={result} />}
        <footer className={s.footer}>
          <span className={s.sourceTag}>{result.origin.label}</span>
          <span>Вклады в разложении не доказывают причинность</span>
        </footer>
      </>}
    </main>}
  </div>;
}
