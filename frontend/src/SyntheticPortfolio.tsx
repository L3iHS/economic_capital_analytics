import { lazy, Suspense, useEffect, useId, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { creditPortfolio, requestCase1, runPath } from './data/case1';
import type { Change, DealDetails, DealPage, DnpvAttribution, DnpvChange, Parameters, PortfolioOptions, ReportDates, Run, Schedule } from './data/case1';
import { formatDate, formatRub, formatSignedRub } from './domain/sensitivity';
import PortfolioSettings, { CompositionLine } from './PortfolioSettings';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';

const DeltaBarChart = lazy(() => import('./components/DeltaBarChart'));
const runKey = 'case1-portfolio-run';
const runQuery = 'portfolio_run';
const pageSize = 50;
const rub = (value: string) => `${formatRub(Number(value))} ₽`;
const signedRub = (value: string) => `${formatSignedRub(Number(value))} ₽`;
const effects = [
  ['settled_payments_effect', 'Погашенные платежи'],
  ['time_effect', 'Течение времени'],
  ['recalculation_effect', 'Пересчёт графика'],
  ['curve_effect', 'Изменение кривой'],
] as const;
const dnpvFactorLabels = {
  settled_payments: 'Прошедшие платежи',
  time: 'Течение времени',
  cashflows: 'График платежей',
  curves: 'Изменение кривых',
  entries: 'Новые сделки',
  exits: 'Выбывшие сделки',
} satisfies Record<keyof DnpvAttribution['factors'], string>;

const availableEffects = (change: Change, market: boolean) =>
  effects.filter(([key]) => key !== 'curve_effect' || (market && change[key] !== undefined));

function message(error: unknown) {
  return error instanceof Error ? error.message : 'Не удалось связаться с сервисом расчёта.';
}

function Effects({ change, market }: { change: Change; market: boolean }) {
  return <dl className={p.metrics}>
    {availableEffects(change, market).map(([key, label]) =>
      <div key={key}><dt>{label}</dt><dd>{signedRub(change[key] ?? '0')}</dd></div>)}
  </dl>;
}

function DnpvMetrics({ change, parameters }: { change: DnpvChange; parameters: ReportDates }) {
  return <dl className={p.metrics}>
    <div><dt>dNPV на {formatDate(parameters.before_date)}</dt><dd>{signedRub(change.before)}</dd></div>
    <div><dt>dNPV на {formatDate(parameters.after_date)}</dt><dd>{signedRub(change.after)}</dd></div>
    <div><dt>ΔdNPV</dt><dd>{signedRub(change.delta)}</dd></div>
  </dl>;
}

function DnpvBreakdown({ change, options, selected, parameters, onSelect }: {
  change: DnpvAttribution; options: [string, string][]; selected: string; parameters: ReportDates;
  onSelect: (scenario: string) => void;
}) {
  const interactions = [...change.interactions].sort((a, b) =>
    Math.abs(Number(b.contribution)) - Math.abs(Number(a.contribution)));
  return <section className={p.panel} aria-label="Изменение dNPV">
    <h2 className={s.sectionTitle}>Изменение dNPV</h2>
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
  </section>;
}

function PaymentTable({ schedule, date }: { schedule: Schedule | null; date: string }) {
  if (!schedule) return <p>На {formatDate(date)} сделки нет в портфеле.</p>;
  return <div className={p.tableScroll} role="region" aria-label={`Платежи на ${formatDate(date)}`} tabIndex={0}>
    <table>
      <caption>График на {formatDate(date)}</caption>
      <thead><tr>
        <th scope="col">Дата платежа</th><th scope="col">Тело</th><th scope="col">Проценты</th>
        <th scope="col">Платёж</th><th scope="col">Остаток</th>
      </tr></thead>
      <tbody>{schedule.payments.map((payment, index) => <tr key={`${payment.date}-${index}`}>
        <th scope="row">{formatDate(payment.date)}</th>
        <td>{rub(payment.principal)}</td><td>{rub(payment.interest)}</td>
        <td>{rub(payment.cashflow)}</td><td>{rub(payment.balance)}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

function DealSchedule({ run, id, scenario, stress, onClose }: {
  run: Run; id: string; scenario: string; stress?: string; onClose: () => void;
}) {
  const heading = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [details, setDetails] = useState<DealDetails>();
  const [error, setError] = useState('');
  useEffect(() => {
    headingRef.current?.focus();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    requestCase1<DealDetails>(`${runPath(run.id)}/deals/${encodeURIComponent(id)}`, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setDetails(result); })
      .catch((error: unknown) => { if (!controller.signal.aborted) setError(message(error)); });
    return () => controller.abort();
  }, [run.id, id]);
  const dnpv = stress && details?.summary.dnpv?.[stress];

  return <section className={p.panel} aria-labelledby={heading}>
    <div className={p.actions}>
      <h2 className={s.sectionTitle} id={heading} ref={headingRef} tabIndex={-1}>Сделка №{id}</h2>
      <button className={s.retryButton} type="button" onClick={onClose}>Закрыть график</button>
    </div>
    {error ? <p role="alert">{error}</p> : details ? <>
      <Effects change={details.summary.scenarios?.[scenario] ?? details.summary}
        market={Boolean(run.summary?.market || run.summary?.curve_source)} />
      {dnpv && <DnpvMetrics change={dnpv} parameters={run.parameters} />}
      <PaymentTable schedule={details.payments.before} date={run.parameters.before_date} />
      <PaymentTable schedule={details.payments.after} date={run.parameters.after_date} />
    </> : <p role="status">Загрузка графика…</p>}
  </section>;
}

function Deals({ run, scenario, stress, offset, setOffset }: {
  run: Run; scenario: string; stress?: string; offset: number; setOffset: (value: number) => void;
}) {
  const [page, setPage] = useState<DealPage>();
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string>();
  const [retry, setRetry] = useState(0);
  const opener = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    requestCase1<DealPage>(`${runPath(run.id)}/deals?offset=${offset}&limit=${pageSize}`, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setPage(result); })
      .catch((error: unknown) => { if (!controller.signal.aborted) setError(message(error)); });
    return () => controller.abort();
  }, [run.id, offset, retry]);

  return <>
    <section className={p.panel} aria-label="Сделки портфеля">
      <h2 className={s.sectionTitle}>Сделки</h2>
      {error && <p role="alert">{error} <button className={s.retryButton} onClick={() => {
        setError(''); setRetry((value) => value + 1);
      }}>Повторить загрузку</button></p>}
      {!page && !error && <p role="status">Загрузка сделок…</p>}
      {page && <>
        <div className={p.tableScroll} role="region" aria-label="Список сделок" tabIndex={0}>
          <table>
            <thead><tr>
              <th scope="col">Сделка</th><th scope="col">PV до</th><th scope="col">PV после</th>
              <th scope="col">ΔPV</th>{stress && <th scope="col">ΔdNPV</th>}
              <th scope="col">Остаток после</th>
            </tr></thead>
            <tbody>{page.items.map((deal) => {
              const change = deal.scenarios?.[scenario] ?? deal;
              const dnpv = stress && deal.dnpv?.[stress];
              return <tr key={deal.deal_id}>
              <th scope="row"><button className={p.dealLink} type="button" aria-expanded={selected === deal.deal_id}
                onClick={(event) => {
                  opener.current = event.currentTarget;
                  setSelected(selected === deal.deal_id ? undefined : deal.deal_id);
                }}>
                №{deal.deal_id}<span className={s.srOnly}> · график платежей</span>
              </button></th>
              <td>{rub(change.pv_before)}</td><td>{rub(change.pv_after)}</td>
              <td>{signedRub(change.delta_pv)}</td>{stress && <td>{dnpv ? signedRub(dnpv.delta) : '—'}</td>}
              <td>{rub(deal.principal_after)}</td>
            </tr>;
            })}</tbody>
          </table>
        </div>
        <div className={p.actions} aria-label="Страницы списка сделок">
          <span>{offset + 1}–{offset + page.items.length} из {page.total}</span>
          <button className={s.retryButton} disabled={offset === 0} onClick={() => setOffset(offset - pageSize)}>
            Предыдущая
          </button>
          <button className={s.retryButton} disabled={offset + pageSize >= page.total}
            onClick={() => setOffset(offset + pageSize)}>Следующая</button>
        </div>
      </>}
    </section>
    {selected && <DealSchedule key={selected} run={run} id={selected} scenario={scenario} stress={stress} onClose={() => {
      setSelected(undefined);
      opener.current?.focus();
    }} />}
  </>;
}

function Result({ run }: { run: Run }) {
  const summary = run.summary!;
  const market = summary.market;
  const reference = summary.curve_source;
  const curves = Object.entries(market?.scenarios ?? reference?.scenarios ?? {});
  const [offset, setOffset] = useState(0);
  const [scenario, setScenario] = useState(curves[0]?.[0] ?? '');
  const change = summary.scenarios?.[scenario] ?? summary.portfolio;
  const stressOptions = curves.filter(([key]) => summary.dnpv?.[key]);
  const stress = stressOptions.find(([key]) => key === scenario)?.[0] ?? stressOptions[0]?.[0];
  const dnpv = stress && summary.dnpv?.[stress];
  const bars = availableEffects(change, curves.length > 0).map(([key, label]) =>
    ({ key, label, value: Number(change[key]) }));
  const input = run.parameters.input === 'uploaded' ? 'Загруженные срезы' : `Команда 1 · seed ${run.parameters.seed}`;
  const curveSource = market ? 'кривые команды 2' : reference ? 'контрольные кривые Excel'
    : run.parameters.input !== 'uploaded' ? `${Number(run.parameters.discount_rate) * 100}% годовых` : '';

  return <>
    <section className={p.panel} aria-label="Оценка портфеля">
      <div className={p.actions}>
        <h2 className={s.sectionTitle}>Оценка портфеля</h2>
        <span>{input}{curveSource && ` · ${curveSource}`}</span>
      </div>
      {curves.length > 0 && <div className={p.fieldsRow}>
        <label>Кривая для сравнения<select value={scenario} onChange={(event) => setScenario(event.target.value)}>
          {curves.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select></label>
      </div>}
      <dl className={p.metrics}>
        <div><dt>PV на {formatDate(run.parameters.before_date)}</dt><dd>{rub(change.pv_before)}</dd></div>
        <div><dt>PV на {formatDate(run.parameters.after_date)}</dt><dd>{rub(change.pv_after)}</dd></div>
        <div><dt>ΔPV</dt><dd>{signedRub(change.delta_pv)}</dd></div>
      </dl>
      <p className={p.subtle}>{summary.exited_deals === undefined
        ? <>Активны на вторую дату — {summary.matched_deals}. Закрыты — {summary.closed_deals}.</>
        : <>На обе даты — {summary.matched_deals}. Новые — {summary.entered_deals}. Выбывшие — {summary.exited_deals}.</>}
      </p>
      {summary.composition && <CompositionLine counts={summary.composition} />}
      <h3 className={p.effectTitle}>Вклады в изменение PV</h3>
      <Effects change={change} market={curves.length > 0} />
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
            {stress && <th scope="col">ΔdNPV</th>}</tr></thead>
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
              {stress && <td>{stressChange ? signedRub(stressChange.delta) : '—'}</td>}
            </tr>;
          })}</tbody>
        </table>
      </div>
    </section>}
    <Deals key={offset} run={run} scenario={scenario} stress={stress} offset={offset} setOffset={setOffset} />
  </>;
}

const defaults = { count: '12', before_date: '2022-08-31', after_date: '2022-09-30', seed: '42', percent: '10' };

function initialRunId() {
  const linked = new URLSearchParams(window.location.search).get(runQuery);
  return linked && /^[a-f0-9]{32}$/.test(linked) ? linked : sessionStorage.getItem(runKey);
}

export default function SyntheticPortfolio() {
  const [form, setForm] = useState(defaults);
  const [portfolio, setPortfolio] = useState<PortfolioOptions>(creditPortfolio);
  const [settingsKey, setSettingsKey] = useState(0);
  const [valuation, setValuation] = useState<'team2' | 'flat'>('team2');
  const [id, setId] = useState(initialRunId);
  const [run, setRun] = useState<Run>();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const [pollError, setPollError] = useState('');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    let timer: number | undefined;
    let first = true;
    async function poll(runId: string) {
      try {
        const next = await requestCase1<Run>(runPath(runId), controller.signal);
        if (controller.signal.aborted) return;
        setRun(next);
        if (first) {
          first = false;
          if (next.parameters.input !== 'uploaded') {
            const { count, seed, before_date, after_date, discount_rate, valuation, portfolio } = next.parameters;
            setForm({ count: String(count), seed: String(seed), before_date, after_date,
              percent: String(Number(discount_rate) * 100) });
            setValuation(valuation ?? 'flat');
            setPortfolio(portfolio ?? { ...creditPortfolio, shares: [25, 25, 25, 25] });
            setSettingsKey((key) => key + 1);
          }
        }
        if (next.status === 'running') timer = window.setTimeout(() => { void poll(runId); }, 800);
      } catch (error) {
        if (!controller.signal.aborted) setPollError(message(error));
      }
    }
    void poll(id);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [id, retry]);

  function change(key: keyof typeof defaults, value: string) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitError('');
    if (form.after_date <= form.before_date) {
      setSubmitError('Вторая дата должна быть позже первой.');
      return;
    }
    setSubmitting(true);
    const parameters: Parameters = {
      count: Number(form.count), seed: Number(form.seed), before_date: form.before_date, after_date: form.after_date,
      discount_rate: (Number(form.percent) / 100).toFixed(8),
      portfolio, valuation,
    };
    try {
      const started = await requestCase1<{ id: string }>('/api/case1/runs', AbortSignal.timeout(15_000), parameters);
      sessionStorage.setItem(runKey, started.id);
      const url = new URL(window.location.href);
      if (url.searchParams.has(runQuery)) {
        url.searchParams.set(runQuery, started.id);
        window.history.replaceState(window.history.state, '', url);
      }
      setRun(undefined);
      setPollError('');
      setId(started.id);
    } catch (error) {
      setSubmitError(message(error));
    } finally {
      setSubmitting(false);
    }
  }

  const busy = submitting || Boolean(id && !pollError && (!run || run.status === 'running'));

  return <div className={p.layout}>
    <h1 className={s.title}>Синтетический портфель</h1>
    <form className={p.panel} onSubmit={(event) => { void submit(event); }}>
      <fieldset className={p.fields} disabled={busy}>
        <div className={p.fieldsRow}>
          <label>Число сделок<input type="number" min="1" max="10000" required value={form.count}
            onChange={(event) => change('count', event.target.value)} /></label>
          <label>Первая дата<input type="date" max="9969-12-31" required value={form.before_date}
            onChange={(event) => change('before_date', event.target.value)} /></label>
          <label>Вторая дата<input type="date" max="9969-12-31" required value={form.after_date}
            onChange={(event) => change('after_date', event.target.value)} /></label>
        </div>
        <PortfolioSettings key={settingsKey} count={Number(form.count)} options={portfolio} onChange={setPortfolio} />
        <div className={p.fieldsRow}>
          <label>Кривые дисконтирования<select value={valuation} onChange={(event) =>
            setValuation(event.target.value === 'flat' ? 'flat' : 'team2')}>
            <option value="team2">MOEX · базовая и 6 стрессов</option><option value="flat">Плоская ставка</option>
          </select></label>
          {valuation === 'flat' && <label>Ставка дисконтирования, %
            <input type="number" step="any" min="-99.999999" required value={form.percent}
              onChange={(event) => change('percent', event.target.value)} /></label>}
        </div>
        <details><summary>Воспроизводимость</summary>
          <div className={p.fieldsRow}><label>Seed<input type="number" step="1" min="-9007199254740991"
            max="9007199254740991" required value={form.seed} onChange={(event) => change('seed', event.target.value)} />
          </label></div>
        </details>
        <div><button className={p.submit} type="submit">Сгенерировать и рассчитать</button></div>
      </fieldset>
      {submitError && <p role="alert">{submitError}</p>}
    </form>
    {run?.status === 'running' && <div className={p.panel}>
      <label className={p.progress} role="status">
        <span>{run.phase === 'loading_curves' ? 'Загружаем кривые команды 2…'
          : `Рассчитано сделок: ${run.processed} из ${run.parameters.count}`}</span>
        <progress value={run.phase === 'loading_curves' ? undefined : run.processed} max={run.parameters.count} />
      </label>
    </div>}
    {busy && run?.status !== 'running' && <p role="status">Запуск расчёта…</p>}
    {pollError && <div className={p.panel} role="alert">{pollError}{' '}
      <button className={s.retryButton} onClick={() => { setPollError(''); setRetry((value) => value + 1); }}>
        Проверить статус
      </button>
    </div>}
    {run?.status === 'failed' && <p className={p.panel} role="alert">Расчёт завершился ошибкой. {run.error}</p>}
    {run?.status === 'completed' && <Result key={run.id} run={run} />}
  </div>;
}
