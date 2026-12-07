import { lazy, Suspense, useState } from 'react';
import type { ReactNode } from 'react';
import { runPath } from './data/case1';
import type { DealPage, Run } from './data/case1';
import { contextFromRun, workspaceHash } from './data/portfolioContext';
import { useCase1Resource } from './data/useCase1Resource';
import { availableEffects, rub, signedRub } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import { BalanceStatus, DealTable, LoadError } from './PortfolioTables';
import { CompositionLine } from './PortfolioSettings';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

const DeltaBarChart = lazy(() => import('./components/DeltaBarChart'));
const HistoryChart = lazy(() => import('./components/PortfolioHistoryChart'));

export type OpenDeals = (runId: string, scenario: string, dealId?: string, portfolio?: string) => void;

function DealPreview({ run, scenario, stress, onOpenDeals }: { run: Run; scenario: string; stress?: string; onOpenDeals: OpenDeals }) {
  const { data, error, retry } = useCase1Resource<DealPage>(`${runPath(run.id)}/deals?limit=5`);
  const profile = run.parameters.input === 'uploaded' ? run.parameters.portfolio_id : undefined;
  return <section className={p.panel} aria-labelledby="portfolio-deal-preview">
    <div className={p.actions}>
      <h2 className={s.sectionTitle} id="portfolio-deal-preview" tabIndex={-1}>Сделки</h2>
      <button className={s.retryButton} type="button" onClick={() => onOpenDeals(run.id, scenario, undefined, profile)}>Все сделки</button>
    </div>
    {error && <LoadError error={error} retry={retry} />}
    {!data && !error && <p role="status">Загрузка сделок…</p>}
    {data && <DealTable deals={data.items} scenario={scenario} stress={stress}
      onSelect={(dealId) => onOpenDeals(run.id, scenario, dealId, profile)} />}
  </section>;
}

export default function PortfolioComparison({ run, scenario, onScenario, renderHistory, onOpenDeals }: {
  run: Run; scenario: string; onScenario: (scenario: string) => void;
  renderHistory: (fallback?: ReactNode, metric?: string) => ReactNode; onOpenDeals: OpenDeals;
}) {
  const summary = run.summary!;
  const [effectsOpen, setEffectsOpen] = useState(false);
  const market = summary.market;
  const reference = summary.curve_source;
  const curves = Object.entries(market?.scenarios ?? reference?.scenarios ?? {});
  const change = summary.scenarios?.[scenario] ?? summary.portfolio;
  const stressOptions = curves.filter(([key]) => summary.dnpv?.[key]);
  const stress = stressOptions.find(([key]) => key === scenario)?.[0];
  const dnpv = stress && summary.dnpv?.[stress];
  const effects = availableEffects(change, curves.length > 0);
  const bars = effects.map(([key, label]) =>
    ({ key, label, value: Number(change[key]) }));
  const { parameters } = run;
  const generated = parameters.input !== 'uploaded';
  const source = generated ? 'Синтетический портфель' : parameters.portfolio_id ?? 'Загруженный портфель';
  const curveSource = market ? 'Кривые MOEX' : reference ? 'Контрольные кривые Excel'
    : generated ? `Плоская ставка ${Number(parameters.discount_rate) * 100}% годовых` : '';
  const curveName = curves.find(([id]) => id === scenario)?.[1];
  const before = formatDate(run.parameters.before_date);
  const after = formatDate(run.parameters.after_date);
  const delta = Number(dnpv ? dnpv.delta : change.delta_pv);
  const metric = dnpv ? 'dNPV' : 'PV';
  const fallback = <div className={p.historyChart}>
    <Suspense fallback={<p role="status">Загрузка графика…</p>}>
      <HistoryChart metric={metric} currency="RUB" points={[
        { date: run.parameters.before_date, value: dnpv ? dnpv.before : change.pv_before, selected: true },
        { date: run.parameters.after_date, value: dnpv ? dnpv.after : change.pv_after, selected: true },
      ]} />
    </Suspense>
  </div>;

  return <>
    <section id="portfolio-comparison" tabIndex={-1} aria-labelledby="portfolio-assessment" className={layout.assessment}>
      <div className={layout.assessmentHeader}>
        <div className={layout.contextGroup}>
          <h2 className={s.sectionTitle} id="portfolio-assessment">{source}</h2>
          <p className={layout.context}>{before} → {after}</p>
          {curveSource && <p className={layout.context}>{curveSource}</p>}
        </div>
        {curves.length > 0 && <div className={p.fieldsRow}>
          <label>Кривая для сравнения<select aria-label="Кривая для сравнения" value={scenario}
            onChange={(event) => onScenario(event.target.value)}>
            {curves.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select></label>
        </div>}
      </div>
      <dl className={layout.kpis}>
        <div><dt>{metric} на <time dateTime={parameters.before_date}>{before}</time></dt>
          <dd>{dnpv ? signedRub(dnpv.before) : rub(change.pv_before)}</dd></div>
        <div><dt>{metric} на <time dateTime={parameters.after_date}>{after}</time></dt>
          <dd>{dnpv ? signedRub(dnpv.after) : rub(change.pv_after)}</dd></div>
        <div className={layout.delta}><dt>Изменение <span>Δ{metric}</span></dt>
          <dd data-direction={delta > 0 ? 'positive' : delta < 0 ? 'negative' : undefined}>
            {signedRub(dnpv ? dnpv.delta : change.delta_pv)}</dd></div>
      </dl>
      <div className={layout.assessmentFooter}>
        {dnpv && <a className={p.download} href={workspaceHash('dnpv-factors', contextFromRun(run, scenario))}>
          К факторам dNPV
        </a>}
        {(generated || market || reference) && <details className={layout.calculationDetails}>
          <summary>Сведения о расчёте</summary>
          {generated && <p>Начальное число генератора (seed) {parameters.seed}</p>}
          {market && <>
            <p>Котировки MOEX {formatDate(market.source_before.curve_date)} {market.source_before.quote_time}
              {' и '}{formatDate(market.source_after.curve_date)} {market.source_after.quote_time}</p>
            <p>Версия сценариев {market.scenario_version}</p>
          </>}
          {reference && <p>Контрольный расчёт {formatDate(reference.reference_date)} · {reference.file}</p>}
        </details>}
      </div>
    </section>
    {renderHistory(fallback, metric)}
    <DealPreview run={run} scenario={scenario} stress={stress} onOpenDeals={onOpenDeals} />
    <details className={p.panel} onToggle={(event) => setEffectsOpen(event.currentTarget.open)}>
      <summary className={p.sectionToggle}>Причины изменения PV</summary>
      {dnpv && <dl className={p.metrics}>
        <div><dt>PV на {before}</dt><dd>{rub(change.pv_before)}</dd></div>
        <div><dt>PV на {after}</dt><dd>{rub(change.pv_after)}</dd></div>
        <div><dt>ΔPV</dt><dd>{signedRub(change.delta_pv)}</dd></div>
      </dl>}
      {curveName && <p className={layout.context}>Кривая · {curveName}</p>}
      <div className={layout.effectGrid}>
        <div className={p.chart}>
          {effectsOpen && <Suspense fallback={<p role="status">Загрузка графика…</p>}>
            <DeltaBarChart items={bars} selectedKey={null} label="Вклады в изменение PV" />
          </Suspense>}
        </div>
        <div className={p.tableScroll} role="region" aria-label="Точные вклады в ΔPV" tabIndex={0}>
          <table>
            <thead><tr><th scope="col">Фактор</th><th scope="col">Вклад в ΔPV</th></tr></thead>
            <tbody>{effects.map(([key, label]) => <tr key={key}>
              <th scope="row">{label}</th><td>{signedRub(change[key] ?? '0')}</td>
            </tr>)}</tbody>
          </table>
        </div>
      </div>
      <BalanceStatus total={change.delta_pv} contributions={effects.map(([key]) => change[key]!)} />
      <p className={p.subtle}>{summary.exited_deals === undefined
        ? <>Активны на вторую дату — {summary.matched_deals}. Закрыты — {summary.closed_deals}.</>
        : <>На обе даты — {summary.matched_deals}. Новые — {summary.entered_deals}. Выбывшие — {summary.exited_deals}.</>}
      </p>
      {summary.composition && <CompositionLine counts={summary.composition} />}
    </details>
    {curves.length > 0 && <details className={p.panel}>
      <summary className={p.sectionToggle}>Базовая и стрессовые кривые</summary>
      <div className={p.tableScroll} role="region" aria-label="Сравнение стрессов" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Кривая</th><th scope="col">PV до</th><th scope="col">К базе до</th>
            <th scope="col">PV после</th><th scope="col">К базе после</th>
            {stressOptions.length > 0 && <th scope="col">ΔdNPV</th>}</tr></thead>
          <tbody>{curves.map(([key, name]) => {
            const item = summary.scenarios?.[key];
            const stressChange = summary.dnpv?.[key];
            return item && <tr key={key}>
              <th scope="row"><button type="button" className={p.dealLink} aria-pressed={scenario === key}
                onClick={() => onScenario(key)}>{name}</button></th>
              <td>{rub(item.pv_before)}</td>
              <td>{item.stress_delta_before !== undefined ? signedRub(item.stress_delta_before) : '—'}</td>
              <td>{rub(item.pv_after)}</td>
              <td>{item.stress_delta_after !== undefined ? signedRub(item.stress_delta_after) : '—'}</td>
              {stressOptions.length > 0 && <td>{stressChange ? signedRub(stressChange.delta) : '—'}</td>}
            </tr>;
          })}</tbody>
        </table>
      </div>
    </details>}
  </>;
}
