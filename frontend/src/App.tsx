import { lazy, Suspense, useEffect, useRef, useSyncExternalStore } from 'react';
import type { OpenDeals } from './PortfolioComparison';
import { dynamicsHash, portfolioRunQuery } from './data/case1';
import s from './App.module.css';

const DealSensitivity = lazy(() => import('./DealSensitivity'));
const Generator = lazy(() => import('./SyntheticPortfolio'));
const PortfolioDynamics = lazy(() => import('./PortfolioDynamics'));
const DnpvAnalysis = lazy(() => import('./DnpvAnalysis'));
const PortfolioDeals = lazy(() => import('./PortfolioDeals'));

const pages = [
  { id: 'npv', label: 'Динамика портфеля' },
  { id: 'dnpv-factors', label: 'Факторы dNPV' },
  { id: 'deal', label: 'Чувствительность сделки' },
  { id: 'portfolio', label: 'Генератор портфеля' },
];

function subscribeNavigation(update: () => void) {
  window.addEventListener('hashchange', update);
  return () => window.removeEventListener('hashchange', update);
}

function locationHash() {
  return window.location.hash;
}

export default function App() {
  const hash = useSyncExternalStore(subscribeNavigation, locationHash);
  const [route, rawParams] = hash.slice(1).split('?');
  const legacyRun = new URLSearchParams(window.location.search).get(portfolioRunQuery);
  const oldPortfolioLink = route === 'portfolio' && !rawParams && /^[a-f0-9]{32}$/.test(legacyRun ?? '');
  const page = route === 'portfolio-deals' ? route
    : !oldPortfolioLink && pages.some(({ id }) => id === route) ? route : 'npv';
  const params = new URLSearchParams(rawParams);
  const run = params.get('run') ?? (oldPortfolioLink ? legacyRun : null);
  const portfolio = params.get('portfolio') ?? undefined;
  const scenario = params.get('scenario') ?? undefined;
  const previousPage = useRef(page);
  useEffect(() => {
    if (previousPage.current === page) return;
    previousPage.current = page;
    window.scrollTo(0, 0);
    document.getElementById('dashboard-content')?.focus({ preventScroll: true });
  }, [page]);

  function openRun(id: string) {
    window.location.hash = dynamicsHash(id);
  }

  const openDeals: OpenDeals = (id, selectedScenario, deal, profile) => {
    const query = new URLSearchParams({ run: id, scenario: selectedScenario });
    if (deal) query.set('deal', deal);
    if (profile) query.set('portfolio', profile);
    window.location.hash = `#portfolio-deals?${query}`;
  };

  return <div className={s.app}>
    <a className={s.skipLink} href="#dashboard-content" onClick={(event) => {
      event.preventDefault();
      document.getElementById('dashboard-content')?.focus();
    }}>К содержимому</a>
    <header className={s.header}>
      <a href="#npv" className={s.brand}>Economic Capital</a>
      <nav className={s.nav} aria-label="Основная навигация">
        {pages.map(({ id, label }) => {
          const active = page === id || (id === 'npv' && page === 'portfolio-deals');
          return <a key={id} href={id === 'portfolio' && legacyRun ? '#portfolio?generator=1' : `#${id}`}
            className={`${s.navButton} ${active ? s.navActive : ''}`}
            aria-current={active ? 'page' : undefined}>{label}</a>;
        })}
      </nav>
    </header>
    <main className={s.main} id="dashboard-content" tabIndex={-1}>
      <Suspense fallback={<div className={s.loading} role="status">Загрузка…</div>}>
        {page === 'npv' && <PortfolioDynamics runId={run ?? undefined} portfolio={portfolio} scenario={scenario}
          onOpenDeals={openDeals} />}
        {page === 'dnpv-factors' && <DnpvAnalysis key={hash} portfolio={portfolio} scenario={scenario}
          series={params.get('series') ?? undefined}
          before={params.get('before') ?? undefined} after={params.get('after') ?? undefined} />}
        {page === 'portfolio' && <Generator onOpenRun={openRun} />}
        {page === 'deal' && <DealSensitivity />}
        {page === 'portfolio-deals' && <PortfolioDeals key={run} />}
      </Suspense>
    </main>
  </div>;
}
