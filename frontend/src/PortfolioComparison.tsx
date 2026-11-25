import { lazy, Suspense, useState } from 'react';
import { runPath } from './data/case1';
import type { DealPage, DnpvAttribution, ReportDates, Run } from './data/case1';
import { useCase1Resource } from './data/useCase1Resource';
import { availableEffects, rub, signedRub } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import PortfolioPayments from './PortfolioPayments';
import { DealTable, DnpvMetrics, Effects, LoadError } from './PortfolioTables';
import { CompositionLine } from './PortfolioSettings';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';

const DeltaBarChart = lazy(() => import('./components/DeltaBarChart'));
const HistoryChart = lazy(() => import('./components/PortfolioHistoryChart'));

function cents(amount: string) {
  const [whole, fraction = ''] = amount.split('.');
  return BigInt(whole + fraction.padEnd(2, '0'));
}

function BalanceStatus({ total, contributions }: { total: string; contributions: string[] }) {
  const balanced = cents(total) === contributions.reduce((sum, amount) => sum + cents(amount), 0n);
  return <p className={balanced ? p.subtle : s.notice}>
    {balanced ? 'Сумма вкладов сходится с изменением.' : 'Сумма вкладов расходится с изменением.'}
  </p>;
}

const dnpvFactorLabels = {
  settled_payments: 'Прошедшие платежи',
  time: 'Течение времени',
  cashflows: 'График платежей',
  curves: 'Изменение кривых',
  entries: 'Новые сделки',
  exits: 'Выбывшие сделки',
} satisfies Record<keyof DnpvAttribution['factors'], string>;

function DnpvBreakdown({ change, options, selected, parameters, onSelect }: {
  change: DnpvAttribution; options: [string, string][]; selected: string; parameters: ReportDates;
  onSelect: (scenario: string) => void;
}) {
  const interactions = [...change.interactions].sort((a, b) =>
    Math.abs(Number(b.contribution)) - Math.abs(Number(a.contribution)));
  return <section className={p.panel} aria-label="Факторы изменения dNPV">
    <h2 className={s.sectionTitle}>Факторы изменения dNPV</h2>
    <div className={p.fieldsRow}>
      <label>Стресс для ΔdNPV<select value={selected} onChange={(event) => onSelect(event.target.value)}>
        {options.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select></label>
    </div>
    <DnpvMetrics change={change} parameters={parameters} />
    <p className={p.subtle}>На каждой дате dNPV — разница между PV стресса и PV базы.</p>
    <div className={p.breakdown}>
      <div>
        <h3 className={p.effectTitle}>Основные вклады</h3>
        <dl className={p.contributions}>
          {Object.entries(dnpvFactorLabels).map(([key, label]) => <div key={key}>
            <dt>{label}</dt><dd>{signedRub(change.factors[key as keyof typeof dnpvFactorLabels])}</dd>
          </div>)}
        </dl>
      </div>
      {interactions.length > 0 && <div>
        <h3 className={p.effectTitle}>Взаимодействия по величине вклада</h3>
        <dl className={p.contributions}>
          {interactions.map(({ factors, contribution }) => <div key={factors.join('+')}>
            <dt>{factors.map((factor) => dnpvFactorLabels[factor]).join(' + ')}</dt>
            <dd>{signedRub(contribution)}</dd>
          </div>)}
        </dl>
      </div>}
    </div>
    {Number(change.rounding_adjustment) !== 0 && <p className={p.subtle}>
      Поправка на округление {signedRub(change.rounding_adjustment)}
    </p>}
    <BalanceStatus total={change.delta} contributions={[
      ...Object.values(change.factors), ...interactions.map(({ contribution }) => contribution),
      change.rounding_adjustment,
    ]} />
  </section>;
}

export type OpenDeals = (runId: string, scenario: string, dealId?: string, portfolio?: string) => void;

function DealPreview({ run, scenario, stress, onOpenDeals }: { run: Run; scenario: string; stress?: string; onOpenDeals: OpenDeals }) {
  const { data, error, retry } = useCase1Resource<DealPage>(`${runPath(run.id)}/deals?limit=5`);
  const profile = run.parameters.input === 'uploaded' ? run.parameters.portfolio_id : undefined;
  return <section className={p.panel} aria-labelledby="portfolio-deal-preview">
    <div className={p.actions}>
      <h2 className={s.sectionTitle} id="portfolio-deal-preview">Сделки</h2>
      <button className={s.retryButton} type="button" onClick={() => onOpenDeals(run.id, scenario, undefined, profile)}>Все сделки</button>
    </div>
    {error && <LoadError error={error} retry={retry} />}
    {!data && !error && <p role="status">Загрузка сделок…</p>}
    {data && <DealTable deals={data.items} scenario={scenario} stress={stress}
      onSelect={(dealId) => onOpenDeals(run.id, scenario, dealId, profile)} />}
  </section>;
}

export default function PortfolioComparison({ run, initialScenario, hasHistory, onOpenDeals }: {
  run: Run; initialScenario?: string; hasHistory: boolean; onOpenDeals: OpenDeals;
}) {
  const summary = run.summary!;
  const market = summary.market;
  const reference = summary.curve_source;
  const curves = Object.entries(market?.scenarios ?? reference?.scenarios ?? {});
  const [scenario, setScenario] = useState(curves.some(([id]) => id === initialScenario) ? initialScenario! : curves[0]?.[0] ?? '');
  const change = summary.scenarios?.[scenario] ?? summary.portfolio;
  const stressOptions = curves.filter(([key]) => summary.dnpv?.[key]);
  const stress = stressOptions.find(([key]) => key === scenario)?.[0];
  const dnpv = stress && summary.dnpv?.[stress];
  const effects = availableEffects(change, curves.length > 0);
  const bars = effects.map(([key, label]) =>
    ({ key, label, value: Number(change[key]) }));
  const input = run.parameters.input === 'uploaded' ? 'Загруженные срезы' : `Генератор · seed ${run.parameters.seed}`;
  const curveSource = market ? 'кривые команды 2' : reference ? 'контрольные кривые Excel'
    : run.parameters.input !== 'uploaded' ? `${Number(run.parameters.discount_rate) * 100}% годовых` : '';
  const source = run.parameters.input === 'uploaded' ? run.parameters.portfolio_id : undefined;

  return <>
    <section className={p.panel} aria-label="Оценка портфеля">
      <div className={p.actions}>
        <h2 className={s.sectionTitle}>Сравнение дат</h2>
        <span>{source && `${source} · `}{input}{curveSource && ` · ${curveSource}`}</span>
      </div>
      {curves.length > 0 && <div className={p.fieldsRow}>
        <label>Кривая для сравнения<select value={scenario} onChange={(event) => setScenario(event.target.value)}>
          {curves.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select></label>
      </div>}
      <dl className={p.metrics}>
        <div><dt>PV будущих потоков на {formatDate(run.parameters.before_date)}</dt><dd>{rub(change.pv_before)}</dd></div>
        <div><dt>PV будущих потоков на {formatDate(run.parameters.after_date)}</dt><dd>{rub(change.pv_after)}</dd></div>
        <div><dt>ΔPV</dt><dd>{signedRub(change.delta_pv)}</dd></div>
      </dl>
      {!hasHistory && <div className={p.historyChart}>
        <Suspense fallback={<p role="status">Загрузка графика…</p>}>
          <HistoryChart metric="PV будущих потоков" currency="RUB" points={[
            { date: run.parameters.before_date, value: change.pv_before, selected: true },
            { date: run.parameters.after_date, value: change.pv_after, selected: true },
          ]} />
        </Suspense>
      </div>}
      <p className={p.subtle}>{summary.exited_deals === undefined
        ? <>Активны на вторую дату — {summary.matched_deals}. Закрыты — {summary.closed_deals}.</>
        : <>На обе даты — {summary.matched_deals}. Новые — {summary.entered_deals}. Выбывшие — {summary.exited_deals}.</>}
      </p>
      {summary.composition && <CompositionLine counts={summary.composition} />}
      <h3 className={p.effectTitle}>Факторы изменения PV</h3>
      <Effects change={change} market={curves.length > 0} />
      <BalanceStatus total={change.delta_pv} contributions={effects.map(([key]) => change[key]!)} />
      <div className={p.chart}>
        <Suspense><DeltaBarChart items={bars} selectedKey={null} label="Вклады в изменение PV" /></Suspense>
      </div>
    </section>
    {stress && dnpv && <DnpvBreakdown change={dnpv} options={stressOptions} selected={stress}
      parameters={run.parameters} onSelect={setScenario} />}
    {curves.length > 0 && <section className={p.panel} aria-label="Стресс-сценарии">
      <h2 className={s.sectionTitle}>Базовая и стрессовые кривые</h2>
      {market && <p className={p.subtle}>
        Котировки MOEX {formatDate(market.source_before.curve_date)} {market.source_before.quote_time}
        {' и '}{formatDate(market.source_after.curve_date)} {market.source_after.quote_time}
        {' · версия сценариев '}{market.scenario_version}
      </p>}
      {reference && <p className={p.subtle}>Контрольный расчёт {formatDate(reference.reference_date)} · {reference.file}</p>}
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
                onClick={() => setScenario(key)}>{name}</button></th>
              <td>{rub(item.pv_before)}</td>
              <td>{item.stress_delta_before !== undefined ? signedRub(item.stress_delta_before) : '—'}</td>
              <td>{rub(item.pv_after)}</td>
              <td>{item.stress_delta_after !== undefined ? signedRub(item.stress_delta_after) : '—'}</td>
              {stressOptions.length > 0 && <td>{stressChange ? signedRub(stressChange.delta) : '—'}</td>}
            </tr>;
          })}</tbody>
        </table>
      </div>
    </section>}
    <PortfolioPayments run={run} />
    <DealPreview run={run} scenario={scenario} stress={stress} onOpenDeals={onOpenDeals} />
  </>;
}
