import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { dynamicsHash, initialPortfolioRunId, runPath } from './data/case1';
import type { DealPage, DealPaymentPage, PaymentPeriod, Run } from './data/case1';
import { useCase1Resource } from './data/useCase1Resource';
import { currencyAmount } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import { DealTable, DnpvMetrics, Effects, LoadError, PageControls, ReportDateSelect } from './PortfolioTables';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';

const pageSize = 50;

function validDealId(value: string) {
  return /^[1-9][0-9]{0,18}$/.test(value) && BigInt(value) <= 9223372036854775807n;
}

function DealPayments({ run, id, scenario, stress }: { run: Run; id: string; scenario: string; stress?: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [period, setPeriod] = useState<PaymentPeriod>('after');
  const [offset, setOffset] = useState(0);
  const path = `${runPath(run.id)}/deals/${encodeURIComponent(id)}/payments`;
  const { data: page, error, retry, previous } = useCase1Resource<DealPaymentPage>(
    `${path}?period=${period}&offset=${offset}&limit=${pageSize}`,
  );
  const total = page?.total ?? (previous?.path.startsWith(`${path}?period=${period}&`) ? previous.data?.total : undefined);
  const date = period === 'before' ? run.parameters.before_date : run.parameters.after_date;
  const currency = page?.currency;
  const dnpv = stress && page?.summary.dnpv?.[stress];

  useEffect(() => { heading.current?.focus(); }, []);

  return <section className={p.panel} aria-labelledby="selected-deal" aria-busy={!page && !error}>
    <h2 className={s.sectionTitle} id="selected-deal" ref={heading} tabIndex={-1}>Сделка №{id}</h2>
    <div className={p.fieldsRow}>
      <ReportDateSelect run={run} period={period} onChange={(next) => { setPeriod(next); setOffset(0); }} />
      {page && !page.closed && page.total > 0 && <a className={p.download} href={`${path}.csv?period=${period}`} download>
        Скачать график для Excel (CSV)
      </a>}
    </div>
    {error && <LoadError error={error} retry={retry} />}
    {!page && !error && <p role="status">Загрузка платежей…</p>}
    {page && <>
      <Effects change={page.summary.scenarios?.[scenario] ?? page.summary}
        market={Boolean(run.summary?.market || run.summary?.curve_source)} />
      {dnpv && <DnpvMetrics change={dnpv} parameters={run.parameters} />}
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
    {total !== undefined && total > 0 && <PageControls kind="платежей" offset={offset} total={total} pageSize={pageSize}
      count={Math.min(pageSize, total - offset)} onChange={setOffset} />}
  </section>;
}

function CompletedDeals({ run, initialDeal, initialScenario }: { run: Run; initialDeal?: string; initialScenario?: string }) {
  const [selected, setSelected] = useState(initialDeal);
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState('');
  const [searchError, setSearchError] = useState('');
  const scenarios = run.summary?.market?.scenarios ?? run.summary?.curve_source?.scenarios;
  const [scenario, setScenario] = useState(initialScenario && scenarios && Object.hasOwn(scenarios, initialScenario)
    ? initialScenario : Object.keys(scenarios ?? {})[0] ?? '');
  const attributions = run.summary?.dnpv;
  const stress = attributions?.[scenario] ? scenario : undefined;
  const portfolio = run.parameters.input === 'uploaded' ? run.parameters.portfolio_id : undefined;
  const path = `${runPath(run.id)}/deals?${filter ? `deal_id=${encodeURIComponent(filter)}&` : ''}`;
  const { data: page, error, retry, previous } = useCase1Resource<DealPage>(`${path}offset=${offset}&limit=${pageSize}`);
  const total = page?.total ?? (previous?.path.startsWith(`${path}offset=`) ? previous.data?.total : undefined);

  function selectDeal(id: string) {
    setSelected(id);
    const params = new URLSearchParams({ run: run.id, deal: id });
    if (scenarios) params.set('scenario', scenario);
    if (portfolio) params.set('portfolio', portfolio);
    window.history.replaceState(null, '', `#portfolio-deals?${params}`);
    if (id === selected) document.getElementById('selected-deal')?.focus();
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
    setFilter(id);
  }

  return <>
    <div><a className={p.download} href={dynamicsHash(run.id, portfolio, scenario)}>К сравнению дат</a></div>
    <section className={p.panel} aria-labelledby="portfolio-deal-list">
      <h2 className={s.sectionTitle} id="portfolio-deal-list">Список сделок</h2>
      <p className={p.subtle}>Отчётные даты {formatDate(run.parameters.before_date)} и {formatDate(run.parameters.after_date)}
        {' · '}сделок в портфеле {run.parameters.count}</p>
      <form className={`${p.fieldsRow} ${p.search}`} onSubmit={findDeal}>
        <label>Номер сделки<input type="search" inputMode="numeric" value={search} onChange={(event) => {
          setSearch(event.target.value);
          setSearchError('');
        }} /></label>
        <button className={p.submit} type="submit">Найти сделку</button>
        {filter && <button className={s.retryButton} type="button" onClick={() => {
          setSearch(''); setSearchError(''); setFilter(''); setOffset(0);
        }}>Показать все сделки</button>}
      </form>
      {searchError && <p role="alert">{searchError}</p>}
      {scenarios && <div className={p.fieldsRow}>
        <label>Кривая для сравнения<select value={scenario} onChange={(event) => setScenario(event.target.value)}>
          {Object.entries(scenarios).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select></label>
      </div>}
      <div aria-busy={!page && !error}>
        {error && <LoadError error={error} retry={retry} />}
        {!page && !error && <p role="status">Загрузка сделок…</p>}
        {page && (page.items.length ? <DealTable deals={page.items} scenario={scenario} stress={stress} selected={selected}
          onSelect={selectDeal} /> : <p>{filter ? `Сделка №${filter} не найдена.` : 'На этой странице нет сделок.'}</p>)}
        {!filter && total !== undefined && total > 0 && <PageControls kind="сделок" offset={offset} total={total}
          pageSize={pageSize} count={Math.min(pageSize, total - offset)} onChange={setOffset} />}
      </div>
    </section>
    {selected && <DealPayments key={selected} run={run} id={selected} scenario={scenario} stress={stress} />}
  </>;
}

export default function PortfolioDeals() {
  const [params] = useState(() => new URLSearchParams(window.location.hash.split('?')[1]));
  const [runId] = useState(() => params.get('run') || initialPortfolioRunId());
  const { data: run, error, retry } = useCase1Resource<Run>(runId ? runPath(runId) : null);
  const deal = params.get('deal');

  return <div className={p.layout}>
    <h1 className={s.title}>Сделки портфеля</h1>
    {run?.status === 'completed' ? <CompletedDeals run={run} initialDeal={deal && validDealId(deal) ? deal : undefined}
      initialScenario={params.get('scenario') ?? undefined} /> : <section className={p.panel} aria-label="Статус расчёта">
      {error && <LoadError error={error} retry={retry} />}
      {!runId && <p>Сначала рассчитайте портфель.</p>}
      {runId && !run && !error && <p role="status">Загрузка расчёта…</p>}
      {run?.status === 'running' && <p role="status">Расчёт выполняется. Список сделок появится после завершения.</p>}
      {run?.status === 'failed' && <p role="alert">Расчёт завершился ошибкой. {run.error}</p>}
      <div className={p.actions}>
        <a className={p.download} href={dynamicsHash(runId ?? undefined, params.get('portfolio') ?? undefined,
          params.get('scenario') ?? undefined)}>К динамике портфеля</a>
        {run?.status === 'running' && <button className={s.retryButton} type="button" onClick={retry}>Проверить статус</button>}
      </div>
    </section>}
  </div>;
}
