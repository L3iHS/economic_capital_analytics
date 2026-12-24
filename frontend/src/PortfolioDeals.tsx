import DealAssessment from './components/DealAssessment';
import { focusDeal, useInitialDealFocus } from './focusDeal';
import SelectField from './components/SelectField';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import type { ReportAssistantContext } from './data/assistant';
import { initialPortfolioRunId, runPath } from './data/case1';
import type { DealPage, DealPaymentPage, PaymentPeriod, RecentRuns, Run } from './data/case1';
import { contextFromRun, scenarioForRun, workspaceHash } from './data/portfolioContext';
import type { PortfolioContext } from './data/portfolioContext';
import { useCase1Resource } from './data/useCase1Resource';
import { usePortfolioPayments } from './data/usePortfolioPayments';
import { currencyAmount, displayCurveName } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import { DealTable, LoadError, PageControls, ReportDateSelect } from './PortfolioTables';
import PortfolioPayments from './PortfolioPayments';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

const pageSize = 50;

function validDealId(value: string) {
  return /^[1-9][0-9]{0,18}$/.test(value) && BigInt(value) <= 9223372036854775807n;
}

function DealPayments({ run, id, scenario, listReady, period, onPeriod }: {
  run: Run; id: string; scenario: string; listReady: boolean; period: PaymentPeriod; onPeriod: (period: PaymentPeriod) => void;
}) {
  const [offset, setOffset] = useState(0);
  const path = `${runPath(run.id)}/deals/${encodeURIComponent(id)}/payments`;
  const { data: page, error, retry, previous } = useCase1Resource<DealPaymentPage>(
    `${path}?period=${period}&offset=${offset}&limit=${pageSize}`,
  );
  const total = page?.total ?? (previous?.path.startsWith(`${path}?period=${period}&`) ? previous.data?.total : undefined);
  const date = period === 'before' ? run.parameters.before_date : run.parameters.after_date;
  const currency = page?.currency;
  const curve = (run.summary?.market ?? run.summary?.curve_source)?.scenarios?.[scenario];

  useInitialDealFocus(listReady && Boolean(page || error));

  return <section className={p.panel} aria-labelledby="selected-deal" aria-busy={!page && !error}>
    <h2 className={s.sectionTitle} id="selected-deal" tabIndex={-1}>Сделка №{id}</h2>
    {curve && <p className={layout.context}>{displayCurveName(curve)}</p>}
    <div className={`${p.fieldsRow} ${layout.dealToolbar}`}>
      <ReportDateSelect run={run} period={period} onChange={(next) => { onPeriod(next); setOffset(0); }} />
      {page && !page.closed && page.total > 0 && <a className={p.download} href={`${path}.csv?period=${period}`} download>
        Скачать график для Excel (CSV)
      </a>}
      {total !== undefined && total > 0 && <PageControls kind="платежей" offset={offset} total={total} pageSize={pageSize}
        count={Math.min(pageSize, total - offset)} onChange={setOffset} />}
    </div>
    {error && <LoadError error={error} retry={retry} />}
    {!page && !error && <p role="status">Загрузка платежей…</p>}
    {page && <>
      <DealAssessment run={run} deal={page.summary} scenario={scenario} />
      {page.closed ? <p>На {formatDate(date)} {run.parameters.input === 'uploaded' ? 'сделки нет в портфеле.' : 'сделка закрыта.'}</p>
        : !page.total ? <p>На эту отчётную дату будущих платежей нет.</p>
          : currency && <div className={`${p.tableScroll} ${p.paymentRows}`} role="region"
            aria-label={`Платежи на ${formatDate(date)}`} tabIndex={0}>
            <table>
              <caption>График на {formatDate(date)}</caption>
              <thead><tr><th scope="col">Дата платежа</th><th scope="col">Тело долга</th><th scope="col">Проценты</th>
                <th scope="col">Платёж</th><th scope="col">Остаток</th></tr></thead>
              <tbody>{page.items.map((payment, index) => <tr key={offset + index}>
                <th scope="row">{formatDate(payment.date)}</th>
                <td>{currencyAmount(payment.principal, currency)}</td><td>{currencyAmount(payment.interest, currency)}</td>
                <td>{currencyAmount(payment.cashflow, currency)}</td><td>{currencyAmount(payment.balance, currency)}</td>
              </tr>)}</tbody>
            </table>
          </div>}
    </>}
  </section>;
}

function CompletedDeals({ run, selected, scenario, onContext, reportAssistantContext }: {
  run: Run; selected?: string; scenario: string; onContext: (next: PortfolioContext, deal?: string) => void;
  reportAssistantContext: ReportAssistantContext;
}) {
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('');
  const [searchError, setSearchError] = useState('');
  const [portfolioPeriod, setPortfolioPeriod] = useState<PaymentPeriod>('after');
  const payments = usePortfolioPayments(run.id, portfolioPeriod);
  const paymentCurrency = selected ? undefined : payments.paymentCurrency;
  const [dealDate, setDealDate] = useState<{ id: string; period: PaymentPeriod }>();
  const dealPeriod = dealDate && dealDate.id === selected ? dealDate.period : 'after';
  const paymentPeriod = selected ? dealPeriod : portfolioPeriod;
  const scenarios = run.summary?.market?.scenarios ?? run.summary?.curve_source?.scenarios;
  const attributions = run.summary?.dnpv;
  const stress = attributions?.[scenario] ? scenario : undefined;
  const context = contextFromRun(run, scenario);
  const path = `${runPath(run.id)}/deals?${filter ? `deal_id=${encodeURIComponent(filter)}&` : ''}`;
  const { data: page, error, retry, previous } = useCase1Resource<DealPage>(`${path}offset=${offset}&limit=${pageSize}`);
  const total = page?.total ?? (previous?.path.startsWith(`${path}offset=`) ? previous.data?.total : undefined);

  const scenarioLabel = scenarios?.[scenario];
  useEffect(() => {
    const label = [selected ? `Сделка №${selected}` : undefined, scenarioLabel && displayCurveName(scenarioLabel)]
      .filter(Boolean).join(' · ');
    reportAssistantContext({ deal_id: selected, payment_period: paymentPeriod, payment_currency: paymentCurrency },
      label || undefined);
  }, [selected, paymentPeriod, paymentCurrency, scenarioLabel, reportAssistantContext]);

  function selectDeal(id: string) {
    onContext(context, id);
    if (id === selected) focusDeal();
  }

  function findDeal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const id = search.trim().replace(/^0+(?=\d)/, '');
    if (!validDealId(id)) {
      setSearchError('Введите номер сделки целиком.');
      return;
    }
    setSearchError('');
    setOffset(0);
    if (selected && selected !== id) onContext(context);
    setFilter(id);
  }

  return <>
    <section className={p.panel} aria-labelledby="portfolio-deal-list">
      <header className={layout.dealListHeader}>
        <div className={layout.pageHeader}>
          <div>
            <h2 className={s.sectionTitle} id="portfolio-deal-list">Список сделок</h2>
            <p className={layout.context}>{formatDate(run.parameters.before_date)} → {formatDate(run.parameters.after_date)}</p>
          </div>
          <form className={`${p.fieldsRow} ${layout.dealSearch}`} onSubmit={findDeal}>
            <label>Номер сделки<input type="search" inputMode="numeric" value={search} onChange={(event) => {
              setSearch(event.target.value);
              setSearchError('');
            }} /></label>
            <button className={p.submit} type="submit">Найти сделку</button>
            {filter && <button className={s.retryButton} type="button" onClick={() => {
              setSearch(''); setSearchError(''); setFilter(''); setOffset(0);
            }}>Показать все сделки</button>}
          </form>
        </div>
        {searchError && <p role="alert">{searchError}</p>}
        <div className={`${p.fieldsRow} ${layout.dealToolbar}`}>
          {scenarios && <label>Кривая для сравнения<SelectField aria-label="Кривая для сравнения" value={scenario}
            onValueChange={(value) => onContext(contextFromRun(run, value), selected)}>
            {Object.entries(scenarios).map(([key, name]) => <option key={key} value={key}>{displayCurveName(name)}</option>)}
          </SelectField></label>}
          {!filter && total !== undefined && total > 0 && <PageControls kind="сделок" offset={offset} total={total}
            pageSize={pageSize} count={Math.min(pageSize, total - offset)} onChange={setOffset} />}
        </div>
      </header>
      <div aria-busy={!page && !error}>
        {error && <LoadError error={error} retry={retry} />}
        {!page && !error && <p role="status">Загрузка сделок…</p>}
        {page && (page.items.length ? <DealTable deals={page.items} scenario={scenario} stress={stress} selected={selected}
          onSelect={selectDeal} /> : <p>{filter ? `Сделка №${filter} не найдена.` : 'На этой странице нет сделок.'}</p>)}
      </div>
    </section>
    {selected && <DealPayments key={selected} run={run} id={selected} scenario={scenario} listReady={Boolean(page || error)}
      period={dealPeriod} onPeriod={(period) => setDealDate({ id: selected, period })} />}
    <PortfolioPayments run={run} period={portfolioPeriod} onPeriod={setPortfolioPeriod} payments={payments} />
  </>;
}

export default function PortfolioDeals({ context, deal, onContext, reportAssistantContext }: {
  context: PortfolioContext; deal: string | null; onContext: (next: PortfolioContext, deal?: string) => void;
  reportAssistantContext: ReportAssistantContext;
}) {
  const unscoped = !context.run && !context.portfolio && !context.before && !context.after;
  const legacyRun = unscoped ? initialPortfolioRunId() : null;
  const latest = useCase1Resource<RecentRuns>(unscoped && !legacyRun ? '/api/case1/runs?limit=1' : null);
  const runId = context.run ?? legacyRun ?? latest.data?.items[0]?.id;
  const needsComparison = !runId && (!unscoped || Boolean(latest.data));
  const { data: run, error, retry } = useCase1Resource<Run>(runId ? runPath(runId) : null);
  const selected = deal && validDealId(deal) ? deal : undefined;
  const scenario = run ? scenarioForRun(run, context.scenario) : undefined;

  useEffect(() => {
    if (run) onContext(contextFromRun(run, scenario), selected);
  }, [run, scenario, selected, onContext]);

  return <div className={p.layout}>
    <h1 className={s.title}>Сделки и платежи</h1>
    {run?.status === 'completed' ? <CompletedDeals key={run.id} run={run} selected={selected}
      scenario={scenario ?? ''} onContext={onContext} reportAssistantContext={reportAssistantContext} />
      : <section className={p.panel} aria-label="Статус расчёта">
      {latest.error && <LoadError error={latest.error} retry={latest.retry} />}
      {error && <LoadError error={error} retry={retry} />}
      {needsComparison && <p>Сравните даты в обзоре или откройте готовый расчёт в разделе «Данные».</p>}
      {((runId && !run && !error) || (unscoped && !runId && !latest.data && !latest.error)) &&
        <p role="status">Загрузка расчёта…</p>}
      {run?.status === 'running' && <p role="status">Расчёт выполняется. Список сделок появится после завершения.</p>}
      {run?.status === 'failed' && <p role="alert">Расчёт завершился ошибкой. {run.error}</p>}
      <div className={p.actions}>
        <a className={p.download} href={workspaceHash('npv', context)}>К обзору портфеля</a>
        {needsComparison && <a className={p.download} href={workspaceHash('data', context)}>Сохранённые расчёты</a>}
        {run?.status === 'running' && <button className={s.retryButton} type="button" onClick={retry}>Проверить статус</button>}
      </div>
    </section>}
  </div>;
}
