import SelectField from './components/SelectField';
import { useState } from 'react';
import type { ReactNode } from 'react';
import { ArrowRight, CalendarDays } from 'lucide-react';
import DeltaBarChart from './components/DeltaBarChart';
import HistoryChart from './components/PortfolioHistoryChart';
import PortfolioStressChart from './components/PortfolioStressChart';
import { runPath } from './data/case1';
import type { DealPage, Run } from './data/case1';
import { factorLabel } from './data/dnpvAnalysis';
import { contextFromRun, workspaceHash } from './data/portfolioContext';
import { useCase1Resource } from './data/useCase1Resource';
import { availableEffects, displayCurveName, rub, signedRub } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import { BalanceStatus, DealTable, LoadError } from './PortfolioTables';
import { CompositionLine } from './PortfolioSettings';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

export type OpenDeals = (runId: string, scenario: string, dealId?: string, portfolio?: string) => void;

export interface ComparisonDates {
  options: string[];
  before: string;
  after: string;
  onChange: (side: 'before' | 'after', date: string) => void;
}

const millions = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2, minimumFractionDigits: 2 });

function Snapshot({ tag, date, metric, value, baseline, dates, busy }: {
  tag: 'A' | 'B'; date: string; metric: string; value: string; baseline: string | undefined;
  dates?: ComparisonDates; busy: boolean;
}) {
  const side = tag === 'A' ? 'before' : 'after';
  const selected = dates?.[side] || date;
  return <div className={layout.snapshot} data-date={tag}>
    <div className={layout.snapshotDate}>
      <span aria-hidden="true">{tag}</span>
      {dates ? <SelectField aria-label={`Дата ${tag}`} value={selected} disabled={busy}
        onValueChange={(value) => dates.onChange(side, value)}>
        {!dates.options.includes(selected) && <option value={selected} disabled>{formatDate(selected)}</option>}
        {dates.options.map((day) => <option key={day} value={day}>{formatDate(day)}</option>)}
      </SelectField> : <time dateTime={date}><CalendarDays size={14} aria-hidden="true" />{formatDate(date)}</time>}
      {selected !== date && <span className={layout.snapshotApplied}>Оценка на {formatDate(date)}</span>}
    </div>
    <dl className={layout.snapshotFigures}>
      <div className={layout.snapshotMetric}>
        <dt>{metric}</dt>
        <dd className={layout.snapshotAmount} title={rub(value)}>
          <span key={value} className={layout.figureEnter}>{millions.format(Number(value) / 1_000_000)} <small>млн ₽</small></span>
        </dd>
      </div>
      {baseline !== undefined && <div className={layout.snapshotBase}>
        <dt>Базовый NPV</dt><dd title={rub(baseline)}>{millions.format(Number(baseline) / 1_000_000)} млн ₽</dd>
      </div>}
    </dl>
  </div>;
}

function PortfolioDrivers({ items, href, metric }: {
  items: { key: string; label: string; amount: string }[]; href?: string; metric: string;
}) {
  const maximum = Math.max(1, ...items.map(({ amount }) => Math.abs(Number(amount))));
  return <aside className={layout.drivers} aria-label={`Факторы изменения ${metric}`}>
    <h2 className={s.sectionTitle}>Вклад факторов в Δ{metric}</h2>
    <ul>
      {items.map(({ key, label, amount }) => <li key={key} data-negative={Number(amount) < 0}>
        <span>{label}</span><strong>{signedRub(amount)}</strong>
        <div className={layout.driverTrack} aria-hidden="true">
          <span style={{ width: `${Math.abs(Number(amount)) / maximum * 100}%` }} />
        </div>
      </li>)}
    </ul>
    {href && <a href={href} className={s.actionLink}>Разложение dNPV<ArrowRight size={14} aria-hidden="true" /></a>}
  </aside>;
}

function DealPreview({ run, scenario, stress, onOpenDeals }: { run: Run; scenario: string; stress?: string; onOpenDeals: OpenDeals }) {
  const { data, error, retry } = useCase1Resource<Pick<DealPage, 'items'>>(`${runPath(run.id)}/leading-deals?scenario=${encodeURIComponent(scenario)}`);
  const profile = run.parameters.input === 'uploaded' ? run.parameters.portfolio_id : undefined;
  return <section className={p.panel} aria-labelledby="portfolio-deal-preview">
    <div className={p.actions}>
      <h2 className={s.sectionTitle} id="portfolio-deal-preview" tabIndex={-1}>
        Сделки с наибольшим вкладом в {stress ? 'ΔdNPV' : 'ΔPV'}
      </h2>
      <button className={s.retryButton} type="button" onClick={() => onOpenDeals(run.id, scenario, undefined, profile)}>Все сделки</button>
    </div>
    {error && <LoadError error={error} retry={retry} />}
    {!data && !error && <p role="status">Загрузка сделок…</p>}
    {data && (data.items.length === 0 ? <p>Нет сделок с ненулевым изменением.</p>
      : <DealTable deals={data.items} scenario={scenario} stress={stress}
        onSelect={(dealId) => onOpenDeals(run.id, scenario, dealId, profile)} />)}
  </section>;
}

export default function PortfolioComparison({ run, scenario, onScenario, renderHistory, onOpenDeals, dates, busy }: {
  run: Run; scenario: string; onScenario: (scenario: string) => void;
  renderHistory: (fallback?: ReactNode, metric?: string) => ReactNode; onOpenDeals: OpenDeals;
  dates?: ComparisonDates; busy: boolean;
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
  const stressRows = stressOptions.flatMap(([id, label]) => {
    const result = summary.dnpv?.[id];
    return result ? [{ id, label: displayCurveName(label), before: result.before, after: result.after, delta: result.delta }] : [];
  });
  const drivers = (dnpv ? [
    ...Object.entries(dnpv.factors).map(([key, amount]) => ({ key, label: factorLabel(key), amount })),
    ...dnpv.interactions.map(({ factors, contribution }) => ({
      key: factors.join('+'), label: factors.map(factorLabel).join(' × '), amount: contribution,
    })),
  ] : effects.map(([key, label]) => ({ key, label, amount: change[key] ?? '0' })))
    .sort((a, b) => Math.abs(Number(b.amount)) - Math.abs(Number(a.amount))).slice(0, 4);
  const bars = effects.map(([key, label]) =>
    ({ key, label, value: Number(change[key]) }));
  const { parameters } = run;
  const curveLabel = curves.find(([id]) => id === scenario)?.[1];
  const curveName = curveLabel && displayCurveName(curveLabel);
  const before = formatDate(run.parameters.before_date);
  const after = formatDate(run.parameters.after_date);
  const delta = Number(dnpv ? dnpv.delta : change.delta_pv);
  const metric = dnpv ? 'dNPV' : 'PV';
  const factorsHref = dnpv ? workspaceHash('dnpv-factors', contextFromRun(run, scenario)) : undefined;
  const fallback = <div className={p.historyChart}>
    <HistoryChart metric={metric} currency="RUB" points={[
      { date: run.parameters.before_date, value: dnpv ? dnpv.before : change.pv_before, selected: true },
      { date: run.parameters.after_date, value: dnpv ? dnpv.after : change.pv_after, selected: true },
    ]} />
  </div>;

  return <>
    <section id="portfolio-comparison" tabIndex={-1} aria-label="Сравнение портфеля" className={layout.assessment}>
      <div className={layout.comparisonBand}>
        <Snapshot tag="A" date={parameters.before_date} metric={metric} value={dnpv ? dnpv.before : change.pv_before}
          baseline={dnpv ? summary.portfolio.pv_before : undefined} dates={dates} busy={busy} />
        <span className={layout.bandLabel}>Изменение {metric}</span>
        <div className={layout.bandLink}>
          <span className={layout.bandDelta} data-negative={delta < 0}>
            <span key={delta} className={layout.figureEnter}>{signedRub(dnpv ? dnpv.delta : change.delta_pv)}</span>
          </span>
          <div className={layout.bandArrow} aria-hidden="true"><ArrowRight size={15} /></div>
        </div>
        <Snapshot tag="B" date={parameters.after_date} metric={metric} value={dnpv ? dnpv.after : change.pv_after}
          baseline={dnpv ? summary.portfolio.pv_after : undefined} dates={dates} busy={busy} />
      </div>
      {stressRows.length > 0 && <div className={layout.comparisonCharts}>
        <PortfolioStressChart rows={stressRows} before={before} after={after} selected={scenario} onSelect={onScenario} />
        <PortfolioDrivers items={drivers} metric={metric} href={factorsHref} />
      </div>}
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
          {effectsOpen && <DeltaBarChart items={bars} selectedKey={null} label="Вклады в изменение PV" />}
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
