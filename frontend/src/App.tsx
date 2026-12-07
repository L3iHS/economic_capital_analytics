import { lazy, Suspense, useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { Activity, ArrowLeft, ChartNoAxesCombined, Database, LayoutDashboard, ListChecks, MessageCircle, Waypoints } from 'lucide-react';
import AssistantPanel from './AssistantPanel';
import type { OpenDeals } from './PortfolioComparison';
import type { AssistantContext, AssistantSelection, AssistantView, ReportAssistantContext } from './data/assistant';
import { dynamicsHash, portfolioRunQuery } from './data/case1';
import { contextForAnalysis, readPortfolioContext, workspaceHash } from './data/portfolioContext';
import type { PortfolioContext } from './data/portfolioContext';
import { formatDate } from './domain/sensitivity';
import s from './App.module.css';

const DealSensitivity = lazy(() => import('./DealSensitivity'));
const Generator = lazy(() => import('./SyntheticPortfolio'));
const PortfolioDynamics = lazy(() => import('./PortfolioDynamics'));
const DnpvAnalysis = lazy(() => import('./DnpvAnalysis'));
const PortfolioDeals = lazy(() => import('./PortfolioDeals'));
const PortfolioData = lazy(() => import('./PortfolioData'));

const pages = [
  { id: 'npv', label: 'Обзор', icon: LayoutDashboard },
  { id: 'dnpv-factors', label: 'Факторы dNPV', icon: Waypoints },
  { id: 'portfolio-deals', label: 'Сделки и платежи', icon: ListChecks },
  { id: 'data', label: 'Данные', icon: Database },
  { id: 'deal', label: 'Анализ сделки', icon: Activity },
] as const;

const assistantViews: Record<string, AssistantView> = {
  npv: 'overview', 'dnpv-factors': 'factors', 'portfolio-deals': 'deals',
  data: 'data', deal: 'deal', portfolio: 'generator',
};

function subscribeNavigation(update: () => void) {
  window.addEventListener('hashchange', update);
  return () => window.removeEventListener('hashchange', update);
}

function locationHash() {
  return window.location.hash;
}

function replaceWorkspaceHash(hash: string) {
  if (locationHash() === hash) return;
  const oldURL = window.location.href;
  window.history.replaceState(window.history.state, '', hash);
  window.dispatchEvent(new HashChangeEvent('hashchange', { oldURL, newURL: window.location.href }));
}

const setOverviewContext = (next: PortfolioContext) => replaceWorkspaceHash(workspaceHash('npv', next));
const setDealsContext = (next: PortfolioContext, deal?: string) =>
  replaceWorkspaceHash(workspaceHash('portfolio-deals', next, deal ? { deal } : undefined));

export default function App() {
  const [assistantOpen, setAssistantOpen] = useState(false);
  const assistantButton = useRef<HTMLButtonElement>(null);
  const [assistantSelection, setAssistantSelection] = useState<{
    hash: string; selection: AssistantSelection; label?: string;
  } | null>(null);
  const hash = useSyncExternalStore(subscribeNavigation, locationHash);
  const [route = '', rawParams] = hash.slice(1).split('?');
  const legacyRun = new URLSearchParams(window.location.search).get(portfolioRunQuery);
  const oldPortfolioLink = route === 'portfolio' && !rawParams && /^[a-f0-9]{32}$/.test(legacyRun ?? '');
  const page = !oldPortfolioLink && (route === 'portfolio' || pages.some(({ id }) => id === route)) ? route : 'npv';
  const params = new URLSearchParams(rawParams);
  const context = readPortfolioContext(params);
  if (oldPortfolioLink && legacyRun) context.run = legacyRun;
  const { run, portfolio } = context;
  const reportAssistantContext: ReportAssistantContext = useCallback((selection, label) => {
    setAssistantSelection((previous) => selection ? { hash, selection, label } : previous?.hash === hash ? null : previous);
  }, [hash]);
  const closeAssistant = useCallback(() => {
    setAssistantOpen(false);
    window.requestAnimationFrame(() => assistantButton.current?.focus({ preventScroll: true }));
  }, []);

  useEffect(() => {
    if (!window.matchMedia('(min-width: 1360px)').matches) return;
    const frame = window.requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
    return () => window.cancelAnimationFrame(frame);
  }, [assistantOpen]);

  const previousPage = useRef(page);
  useEffect(() => {
    if (previousPage.current === page) return;
    previousPage.current = page;
    window.scrollTo(0, 0);
    document.getElementById('dashboard-content')?.focus({ preventScroll: true });
  }, [page]);

  function openRun(id: string, profile?: string) {
    window.location.hash = dynamicsHash(id, profile);
  }

  const openDeals: OpenDeals = (id, selectedScenario, deal, profile) => {
    window.location.assign(workspaceHash('portfolio-deals',
      { ...context, run: id, scenario: selectedScenario, portfolio: profile },
      deal ? { deal } : undefined));
  };

  const dataHref = workspaceHash('data', context);
  const generatorHref = workspaceHash('portfolio', context, { generator: '1' });
  const overviewHref = workspaceHash('npv', context);
  const view = assistantViews[page] ?? 'overview';
  const viewSelection = assistantSelection?.hash === hash ? assistantSelection : null;
  const portfolioView = view === 'overview' || view === 'factors' || view === 'deals';
  const assistantContext: AssistantContext = {
    view,
    ...portfolioView && {
      run_id: run, portfolio_id: portfolio, series_id: context.series, scenario: context.scenario,
      before: context.before, after: context.after,
    },
    ...view === 'deals' && { deal_id: params.get('deal') ?? undefined },
    ...view === 'deal' && { sensitivity_source: 'excel' as const },
    ...viewSelection?.selection,
  };
  if (view === 'factors' && viewSelection && (
    assistantContext.portfolio_id !== portfolio || assistantContext.series_id !== context.series ||
    assistantContext.before !== context.before || assistantContext.after !== context.after
  )) delete assistantContext.run_id;
  const title = pages.find(({ id }) => page === id)?.label ?? (view === 'generator' ? 'Генератор портфеля' : 'Обзор');
  const dates = assistantContext.before && assistantContext.after
    ? `${formatDate(assistantContext.before)} → ${formatDate(assistantContext.after)}` : undefined;
  const profile = assistantContext.portfolio_id === 'demo:synthetic-monthly'
    ? 'Синтетический портфель' : assistantContext.portfolio_id;
  const caption = [profile, dates, viewSelection?.label].filter(Boolean).join(' · ') || title;

  return <div className={`${s.app} ${assistantOpen ? s.appWithAssistant : ''}`}>
    <a className={s.skipLink} href="#dashboard-content" onClick={(event) => {
      event.preventDefault();
      document.getElementById('dashboard-content')?.focus();
    }}>К содержимому</a>
    <header className={s.header}>
      <a href={overviewHref} className={s.brand}>
        <span className={s.brandMark}><ChartNoAxesCombined size={16} aria-hidden="true" /></span>
        Экономический капитал
      </a>
      <nav className={s.nav} aria-label="Основная навигация">
        {pages.map(({ id, label, icon: Icon }) => {
          const active = page === id || (id === 'data' && page === 'portfolio');
          return <a key={id} href={workspaceHash(id, context)}
            className={`${s.navButton} ${active ? s.navActive : ''}`}
            aria-current={active ? 'page' : undefined}>
            <Icon size={15} strokeWidth={1.75} aria-hidden="true" />{label}
          </a>;
        })}
      </nav>
      <button type="button" ref={assistantButton} className={s.assistantTrigger} aria-label="Помощник"
        aria-expanded={assistantOpen} aria-controls="dashboard-assistant"
        onClick={() => assistantOpen ? closeAssistant() : setAssistantOpen(true)}>
        <MessageCircle size={17} strokeWidth={1.75} aria-hidden="true" /><span>Помощник</span>
      </button>
    </header>
    <main className={s.main} id="dashboard-content" tabIndex={-1}>
      <div className={s.page} key={page}>
        <Suspense fallback={<div className={s.loading} role="status">Загрузка…</div>}>
          {page === 'npv' && <PortfolioDynamics context={context} onContext={setOverviewContext}
            dataHref={dataHref} generatorHref={generatorHref} onOpenDeals={openDeals}
            reportAssistantContext={reportAssistantContext} />}
          {page === 'dnpv-factors' && <DnpvAnalysis key={hash} context={context} method={params.get('method')}
            onApply={(selection, method) => replaceWorkspaceHash(workspaceHash('dnpv-factors',
              contextForAnalysis(context, selection), { method }))}
            onPortfolio={(id) => { window.location.hash = workspaceHash('dnpv-factors', { portfolio: id }); }}
            reportAssistantContext={reportAssistantContext} />}
          {page === 'data' && <PortfolioData runId={run} portfolio={portfolio}
            generatorHref={generatorHref} onOpenRun={openRun} />}
          {page === 'portfolio' && <><a href={dataHref} className={s.backLink}><ArrowLeft size={15} aria-hidden="true" />К данным</a>
            <Generator onOpenRun={openRun} /></>}
          {page === 'deal' && <DealSensitivity reportAssistantContext={reportAssistantContext} />}
          {page === 'portfolio-deals' && <PortfolioDeals context={context}
            deal={params.get('deal')} onContext={setDealsContext} reportAssistantContext={reportAssistantContext} />}
        </Suspense>
      </div>
    </main>
    <AssistantPanel open={assistantOpen} onClose={closeAssistant} context={assistantContext} caption={caption} />
  </div>;
}
