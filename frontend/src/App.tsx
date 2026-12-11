import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import { Activity, ArrowLeft, ChartNoAxesCombined, Database, LayoutDashboard, ListChecks, MessageCircle, PanelsTopLeft, Sparkles, Waypoints } from 'lucide-react';
import AssistantPanel from './AssistantPanel';
import DealSensitivity from './DealSensitivity';
import DnpvAnalysis from './DnpvAnalysis';
import type { OpenDeals } from './PortfolioComparison';
import PortfolioData from './PortfolioData';
import PortfolioDeals from './PortfolioDeals';
import PortfolioDynamics from './PortfolioDynamics';
import Generator from './SyntheticPortfolio';
import type { AssistantContext, AssistantSelection, AssistantView, ReportAssistantContext } from './data/assistant';
import { dynamicsHash, portfolioRunQuery } from './data/case1';
import type { Method } from './data/dnpvAnalysis';
import { contextForAnalysis, contextForWorkspace, readPortfolioContext, workspaceHash } from './data/portfolioContext';
import type { AnalysisSelection, PortfolioContext } from './data/portfolioContext';
import { displayPortfolioName } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import legacy from './classic/App.module.css';
import './classic/classic.css';
import s from './App.module.css';

const pages = [
  { id: 'npv', label: 'Обзор', icon: LayoutDashboard },
  { id: 'dnpv-factors', label: 'Факторы dNPV', icon: Waypoints },
  { id: 'portfolio-deals', label: 'Сделки и платежи', icon: ListChecks },
  { id: 'data', label: 'Данные', icon: Database },
  { id: 'deal', label: 'Анализ сделки', icon: Activity },
] as const;

const loadClassic = () => import('./classic/ClassicPages');
const ClassicPages = lazy(loadClassic);
const designKey = 'ecap-dashboard-design';

function savedDesign() {
  try { return localStorage.getItem(designKey) === 'classic'; }
  catch { return false; }
}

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

function WorkspaceNavigation({ page, context, classic }: {
  page: string; context: PortfolioContext; classic: boolean;
}) {
  const nav = useRef<HTMLElement>(null);
  const [hovered, setHovered] = useState<string>();
  const active = page === 'portfolio' ? 'data' : page;
  const target = hovered ?? active;

  useLayoutEffect(() => {
    if (classic) return;
    const container = nav.current;
    const link = container?.querySelector<HTMLElement>(`[data-section="${target}"]`);
    if (!container || !link) return;
    const measure = () => {
      container.style.setProperty('--nav-x', `${link.offsetLeft}px`);
      container.style.setProperty('--nav-width', `${link.offsetWidth}px`);
    };
    measure();
    const resize = new ResizeObserver(measure);
    resize.observe(container);
    resize.observe(link);
    return () => resize.disconnect();
  }, [target, classic]);

  return <nav ref={nav} className={classic ? legacy.nav : s.nav} aria-label="Основная навигация"
    onPointerLeave={() => setHovered(undefined)}>
    {pages.map(({ id, label, icon: Icon }) => <a key={id} href={workspaceHash(id, context)}
      className={classic ? `${legacy.navButton} ${active === id ? legacy.navActive : ''}` : s.navButton}
      data-section={id} aria-current={active === id ? 'page' : undefined}
      onPointerEnter={(event) => { if (event.pointerType === 'mouse') setHovered(id); }}
      onFocus={() => setHovered(id)} onBlur={() => setHovered(undefined)}>
      <Icon size={15} strokeWidth={1.75} aria-hidden="true" />{label}
    </a>)}
    {!classic && <span className={s.navIndicator} aria-hidden="true" />}
  </nav>;
}

export default function App() {
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [classic, setClassic] = useState(savedDesign);
  const [sourceVisit, setSourceVisit] = useState(0);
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
  const context = contextForWorkspace(page, readPortfolioContext(params));
  if (oldPortfolioLink && legacyRun) context.run = legacyRun;
  const { run, portfolio } = context;
  const assistantScope = page === 'deal' ? '#deal' : hash;
  const reportAssistantContext: ReportAssistantContext = useCallback((selection, label) => {
    setAssistantSelection((previous) => selection ? { hash: assistantScope, selection, label }
      : previous?.hash === assistantScope ? null : previous);
  }, [assistantScope]);
  const closeAssistant = useCallback(() => {
    setAssistantOpen(false);
    window.requestAnimationFrame(() => assistantButton.current?.focus({ preventScroll: true }));
  }, []);
  useLayoutEffect(() => {
    const design = classic ? 'classic' : 'modern';
    document.documentElement.dataset.dashboardDesign = design;
    try { localStorage.setItem(designKey, design); }
    catch { /* The choice still applies in this session. */ }
  }, [classic]);

  function navigateToSource(href: string) {
    if (window.matchMedia('(max-width: 640px)').matches) setAssistantOpen(false);
    if (href === locationHash()) {
      if (href.startsWith('#deal?focus=')) setSourceVisit((visit) => visit + 1);
      else window.requestAnimationFrame(() => document.getElementById('dashboard-content')?.focus());
    }
  }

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
  const onApplyAnalysis = (selection: AnalysisSelection, method: Method) =>
    replaceWorkspaceHash(workspaceHash('dnpv-factors', contextForAnalysis(context, selection), { method }));
  const onAnalysisPortfolio = (id: string) => { window.location.hash = workspaceHash('dnpv-factors', { portfolio: id }); };
  const view = assistantViews[page] ?? 'overview';
  const viewSelection = assistantSelection?.hash === assistantScope ? assistantSelection : null;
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
  const profile = assistantContext.portfolio_id ? displayPortfolioName(assistantContext.portfolio_id) : undefined;
  const caption = [profile, dates, viewSelection?.label].filter(Boolean).join(' · ') || title;
  const AsstIcon = classic ? MessageCircle : Sparkles;
  const shell = classic ? legacy : s;

  return <div className={`${shell.app} ${assistantOpen ? shell.appWithAssistant : ''}`}>
    <a className={shell.skipLink} href="#dashboard-content" onClick={(event) => {
      event.preventDefault();
      document.getElementById('dashboard-content')?.focus();
    }}>К содержимому</a>
    <header className={classic ? `${shell.header} ${s.classicHeader}` : shell.header}>
      <a href={overviewHref} className={shell.brand}>
        {classic ? <span className={legacy.brandMark}><ChartNoAxesCombined size={16} aria-hidden="true" /></span>
          : <svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" className={s.brandMark}>
          <rect x="3" y="3" width="13" height="13" rx="2" fill="none" stroke="currentColor" strokeWidth="1.6" />
          <rect x="9" y="9" width="12" height="12" rx="2" fill="var(--color-accent)" />
        </svg>}
        <span>Экономический капитал</span>
      </a>
      <WorkspaceNavigation page={page} context={context} classic={classic} />
      <div className={`${s.headerActions} ${classic ? s.classicActions : ''}`}>
        <button type="button" className={s.designToggle} aria-label={classic ? 'Новый дизайн' : 'Классический дизайн'}
          title={classic ? 'Новый дизайн' : 'Классический дизайн'}
          onPointerEnter={() => { if (!classic) void loadClassic().catch(() => {}); }}
          onClick={() => {
            document.documentElement.dataset.dashboardDesign = classic ? 'modern' : 'classic';
            setClassic(!classic);
          }}>
          <PanelsTopLeft size={15} aria-hidden="true" /><span>{classic ? 'Новый' : 'Классический'}</span>
        </button>
        <button type="button" ref={assistantButton} className={shell.assistantTrigger} aria-label="Помощник"
          aria-expanded={assistantOpen} aria-controls="dashboard-assistant"
          onClick={() => assistantOpen ? closeAssistant() : setAssistantOpen(true)}>
          <AsstIcon size={classic ? 17 : 15} strokeWidth={1.75} aria-hidden="true" /><span>Помощник</span>
        </button>
      </div>
    </header>
    <main className={shell.main} id="dashboard-content" tabIndex={-1}>
      {classic ? <Suspense fallback={<p role="status">Загружаем классический вид…</p>}>
        <ClassicPages page={page} hash={hash} params={params} context={context}
          dataHref={dataHref} generatorHref={generatorHref} onOverviewContext={setOverviewContext}
          onDealsContext={setDealsContext} onOpenDeals={openDeals} onOpenRun={openRun}
          onApplyAnalysis={onApplyAnalysis} onAnalysisPortfolio={onAnalysisPortfolio}
          reportAssistantContext={reportAssistantContext} sourceVisit={sourceVisit} />
      </Suspense> : <div className={s.pageEnter} key={page}>
      {page === 'npv' && <PortfolioDynamics context={context} onContext={setOverviewContext}
        dataHref={dataHref} generatorHref={generatorHref} onOpenDeals={openDeals}
        reportAssistantContext={reportAssistantContext} />}
      {page === 'dnpv-factors' && <DnpvAnalysis key={hash} context={context} method={params.get('method')}
        onApply={onApplyAnalysis}
        onPortfolio={onAnalysisPortfolio}
        reportAssistantContext={reportAssistantContext} />}
      {page === 'data' && <PortfolioData runId={run} portfolio={portfolio}
        generatorHref={generatorHref} onOpenRun={openRun} />}
      {page === 'portfolio' && <><a href={dataHref} className={s.backLink}><ArrowLeft size={15} aria-hidden="true" />К данным</a>
        <Generator onOpenRun={openRun} /></>}
      {page === 'deal' && <DealSensitivity reportAssistantContext={reportAssistantContext}
        sourceFocus={params.get('focus')} sourceVisit={sourceVisit} />}
      {page === 'portfolio-deals' && <PortfolioDeals context={context}
        deal={params.get('deal')} onContext={setDealsContext} reportAssistantContext={reportAssistantContext} />}
      </div>}
    </main>
    <AssistantPanel open={assistantOpen} classic={classic} onClose={closeAssistant} context={assistantContext} caption={caption}
      onNavigate={navigateToSource} />
  </div>;
}
