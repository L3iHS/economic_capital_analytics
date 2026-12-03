import { useState } from 'react';
import type { ReactNode } from 'react';
import { analysisPath, demoPortfolio, factorLabel, productLabel } from './data/dnpvAnalysis';
import type { AnalysisResult, AnalysisSeries, AnalysisSources, Method, ModelQuality } from './data/dnpvAnalysis';
import { useCase1Resource } from './data/useCase1Resource';
import { rub, signedRub } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import { LoadError } from './PortfolioTables';
import s from './App.module.css';
import a from './DnpvAnalysis.module.css';
import p from './SyntheticPortfolio.module.css';

type Selection = { scenario: string; before: string; after: string; method: Method };

function ContributionBars({ title, label, rows, selected, onSelect }: {
  title: string; label: string;
  rows: { key: string; name: string; amount: string }[];
  selected?: string; onSelect?: (key: string) => void;
}) {
  const scale = Math.max(0, ...rows.map(({ amount }) => Math.abs(Number(amount))));
  return <table className={a.barTable}>
    <caption>{title}</caption>
    <thead><tr><th scope="col">{label}</th>
      <th scope="col" className={a.magnitude} title="Относительно наибольшего вклада в этой таблице">Величина</th>
      <th scope="col" className={a.amount}>Вклад, ₽</th></tr></thead>
    <tbody>{rows.map(({ key, name, amount }) => {
      const value = Number(amount);
      const tone = value > 0 ? a.positive : value < 0 ? a.negative : '';
      return <tr key={key} className={selected === key ? a.selected : undefined}>
        <th scope="row">{onSelect
          ? <button type="button" className={a.factor} aria-pressed={selected === key}
            title="Выбрать для детализации по сделкам" onClick={() => onSelect(key)}>{name}</button>
          : name}</th>
        <td className={a.magnitude}><span aria-hidden="true" className={a.track}>
          <span className={`${a.fill} ${tone}`} style={{ width: `${scale ? Math.abs(value) / scale * 100 : 0}%` }} />
        </span></td>
        <td className={`${a.amount} ${tone}`}>{signedRub(amount)}</td>
      </tr>;
    })}</tbody>
  </table>;
}

function Quality({ quality, holdout }: { quality: ModelQuality; holdout?: boolean }) {
  return <details className={p.panel}>
    <summary className={p.sectionToggle}>Проверка CatBoost</summary>
    <p>Проверено только на синтетических данных. Качество на банковских данных неизвестно.</p>
    <p className={p.subtle}>Обучение {formatDate(quality.train_from)}–{formatDate(quality.train_through)}
      {' · '}{quality.train_rows.toLocaleString('ru-RU')} сделок по датам.
      Проверка {formatDate(quality.test_from)}–{formatDate(quality.test_through)}
      {' · '}{quality.test_rows.toLocaleString('ru-RU')} сделок по датам и {quality.test_transitions} месячных перехода.</p>
    <dl className={p.metrics}>
      <div><dt>Средняя ошибка dNPV сделки</dt><dd>{rub(quality.deal_mae)}</dd></div>
      <div><dt>Средняя ошибка месячного ΔdNPV портфеля</dt><dd>{rub(quality.delta_mae)}</dd></div>
      <div><dt>Ошибка прогноза «ΔdNPV = 0»</dt><dd>{rub(quality.no_change_mae)}</dd></div>
    </dl>
    {!holdout && <p className={p.subtle}>Выбранный период включает срезы, использованные при обучении.</p>}
    {Number(quality.delta_mae) >= Number(quality.no_change_mae) &&
      <p role="status">На отложенных месяцах модель уступает или равна прогнозу без изменений.</p>}
  </details>;
}

function PeriodResult({ result, monthly, current }: { result: AnalysisResult; monthly: ReactNode; current: boolean }) {
  const value = result.selected;
  const entries = Object.entries(value.contributions);
  const period = `${value.before}:${value.after}`;
  const [selection, setSelection] = useState<{ period: string; factor: string }>();
  const factor = (selection?.period === period ? selection.factor : entries[0]?.[0]) ?? '';
  const setFactor = (factor: string) => setSelection({ period, factor });
  const factors = entries.map(([key, amount]) => ({ key, name: factorLabel(key), amount }));
  const interactions = value.interactions.filter(({ contribution }) => Number(contribution) !== 0)
    .map(({ factors, contribution }) => ({
      key: factors.join('/'), name: factors.map(factorLabel).join(' × '), amount: contribution,
    }));
  const schedule = value.schedule_drivers;
  return <>
    {current && <section key={period} className={p.panel} aria-label="Изменение dNPV за период">
      <h2 className={s.sectionTitle}>Изменение dNPV за период</h2>
      <dl className={p.metrics}>
        <div><dt>dNPV на {formatDate(value.before)}</dt><dd>{rub(value.dnpv_before)}</dd></div>
        <div><dt>dNPV на {formatDate(value.after)}</dt><dd>{rub(value.dnpv_after)}</dd></div>
        <div><dt>Расчётный ΔdNPV</dt><dd>{signedRub(value.delta)}</dd></div>
        {value.predicted_delta !== undefined && <>
          <div><dt>ΔdNPV по модели с учётом состава</dt><dd>{signedRub(value.predicted_delta)}</dd></div>
          <div><dt>Необъяснённый остаток</dt><dd>{signedRub(value.residual)}</dd></div>
        </>}
      </dl>
      <div className={a.comparison}>
        <section aria-label="Факторы">
          <ContributionBars title="Вклады факторов" label="Фактор" rows={factors} selected={factor} onSelect={setFactor} />
          {Number(value.rounding) !== 0 && <p className={p.subtle}>Округление {signedRub(value.rounding)}</p>}
        </section>
        <section aria-label="Взаимодействия">
          {interactions.length > 0 ? <>
            <ContributionBars title="Взаимодействия факторов" label="Комбинация" rows={interactions} />
            <p className={p.subtle}>Совместные эффекты уже входят во вклады факторов.</p>
          </> : <>
            <h3 className={a.emptyTitle}>Взаимодействия факторов</h3>
            <p className={p.subtle}>Ненулевых взаимодействий за период нет.</p>
          </>}
        </section>
      </div>
      {schedule && <details className={p.factorDetail}>
        <summary className={p.sectionToggle}>Из чего сложился вклад графика</summary>
        <dl className={p.contributions}>
          {Object.entries({ ...schedule.contributions, other_schedule: schedule.other }).map(([key, amount]) =>
            <div key={key}><dt>{factorLabel(key)}</dt><dd>{signedRub(amount)}</dd></div>)}
        </dl>
        <p className={p.subtle}>Совместный эффект остатка и договорной ставки {signedRub(schedule.interaction)}.
          Остаток сравнивается с плановым значением на вторую дату.</p>
      </details>}
    </section>}
    {monthly}
    {current && <details key={`deals:${period}`} className={p.panel}>
      <summary className={p.sectionToggle}>Вклад по видам сделок и договорам</summary>
      <div className={p.fieldsRow}>
        <label>Фактор для детализации
          <select value={factor} onChange={(event) => setFactor(event.target.value)}>
            {entries.map(([key]) => <option value={key} key={key}>{factorLabel(key)}</option>)}
          </select>
        </label>
      </div>
      {value.segments.length > 0 && <dl className={p.contributions}>
        {value.segments.map(({ product, contributions }) => <div key={product}>
          <dt>{productLabel(product)}</dt><dd>{signedRub(contributions[factor] ?? '0')}</dd>
        </div>)}
      </dl>}
      <h3 className={p.effectTitle}>Крупнейшие сделки по абсолютному ΔdNPV</h3>
      <div className={p.tableScroll} role="region" aria-label="Вклады по договорам" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Сделка</th><th scope="col">Вид</th>
            <th scope="col">Расчётный ΔdNPV</th><th scope="col">{factorLabel(factor)}</th></tr></thead>
          <tbody>{value.deals.map((deal) => <tr key={deal.deal_id}>
            <th scope="row">{deal.deal_id}</th><td>{productLabel(deal.product)}</td>
            <td>{signedRub(deal.delta)}</td><td>{signedRub(deal.contributions[factor] ?? '0')}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>}
    {current && value.quality && <Quality quality={value.quality} holdout={value.holdout} />}
  </>;
}

function Monthly({ result, select }: { result: AnalysisResult; select: (before: string, after: string) => void }) {
  const [focus, setFocus] = useState('');
  const factors = Object.keys(result.selected.contributions);
  return <section className={p.panel} aria-label="Факторы по месяцам">
    <h2 className={s.sectionTitle}>Факторы по месяцам</h2>
    <div className={p.fieldsRow}><label>Вклад в таблице
      <select value={focus} onChange={(event) => setFocus(event.target.value)}>
        <option value="">Крупнейший фактор месяца</option>
        {factors.map((key) => <option key={key} value={key}>{factorLabel(key)}</option>)}
      </select></label>
    </div>
    {result.gaps.length > 0 && <p className={p.subtle}>Между срезами есть пропуски: {
      result.gaps.map(({ before, after }) => `${formatDate(before)}–${formatDate(after)}`).join(', ')
    }.</p>}
    {result.history.length ? <div className={p.tableScroll} role="region" aria-label="Помесячные вклады" tabIndex={0}>
      <table>
        <thead><tr><th scope="col">Период</th><th scope="col">Расчётный ΔdNPV</th><th scope="col">Фактор</th>
          <th scope="col">Вклад</th>{result.method === 'model' && <th scope="col">Остаток модели</th>}</tr></thead>
        <tbody>{result.history.map((row) => {
          const key = focus || Object.keys(row.contributions)[0] || '';
          return <tr key={row.after}>
            <th scope="row"><button type="button" className={s.retryButton} onClick={() => select(row.before, row.after)}>
              {formatDate(row.before)} → {formatDate(row.after)}
            </button></th>
            <td>{signedRub(row.delta)}</td><td>{factorLabel(key)}</td><td>{signedRub(row.contributions[key] ?? '0')}</td>
            {result.method === 'model' && <td>{signedRub(row.residual)}</td>}
          </tr>;
        })}</tbody>
      </table>
    </div> : <p className={p.subtle}>В этой серии нет пары соседних месяцев.</p>}
  </section>;
}

function AnalysisControls({ portfolio, series, model, initial, sources }: {
  portfolio: string; series: AnalysisSeries; model: boolean; initial: Partial<Selection>; sources: ReactNode;
}) {
  const scenarios = Object.entries(series.scenarios);
  const [draft, setDraft] = useState<Selection>(() => ({
    scenario: initial.scenario && series.scenarios[initial.scenario] ? initial.scenario : scenarios[0]?.[0] ?? '',
    before: initial.before && series.dates.includes(initial.before) ? initial.before : series.dates.at(-2) ?? '',
    after: initial.after && series.dates.includes(initial.after) ? initial.after : series.dates.at(-1) ?? '',
    method: 'direct',
  }));
  const [request, setRequest] = useState(draft);
  const valid = Boolean(draft.scenario && draft.before && draft.after && draft.before < draft.after);
  const path = request.scenario && request.before && request.before < request.after
    ? `${analysisPath}?` + new URLSearchParams({ ...request, portfolio, series_id: series.id }) : null;
  const { data, error, previous, retry } = useCase1Resource<AnalysisResult>(path);
  const previousParams = previous ? new URLSearchParams(previous.path.split('?')[1]) : null;
  const monthly = data ?? (previousParams?.get('method') === request.method && previousParams.get('scenario') === request.scenario
    ? previous?.data : undefined);
  const select = (before: string, after: string) => {
    const next = { ...request, before, after };
    setDraft(next);
    setRequest(next);
  };
  const context = `${request.method}:${request.scenario}`;
  return <>
    <section className={p.panel} aria-labelledby="factor-filters">
      <h2 className={s.sectionTitle} id="factor-filters">Параметры анализа</h2>
      <form className={`${p.fieldsRow} ${p.search}`} onSubmit={(event) => { event.preventDefault(); if (valid) setRequest(draft); }}>
        {sources}
        <label>Метод<select value={draft.method} onChange={(event) =>
          setDraft({ ...draft, method: event.target.value as Method })}>
          <option value="direct">Калькулятор + значения Шепли</option>
          {model && <option value="model">CatBoost + TreeSHAP</option>}
        </select></label>
        <label>Стресс<select value={draft.scenario} onChange={(event) => setDraft({ ...draft, scenario: event.target.value })}>
          {scenarios.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <label>Первая дата<select value={draft.before} onChange={(event) => setDraft({ ...draft, before: event.target.value })}>
          {series.dates.map((date) => <option key={date} value={date}>{formatDate(date)}</option>)}
        </select></label>
        <label>Вторая дата<select value={draft.after} onChange={(event) => setDraft({ ...draft, after: event.target.value })}>
          {series.dates.map((date) => <option key={date} value={date}>{formatDate(date)}</option>)}
        </select></label>
        <button className={p.submit} disabled={!valid}>Рассчитать</button>
      </form>
      {!model && <p className={p.subtle}>CatBoost доступен на встроенной синтетической истории.</p>}
      {!valid && <p className={p.subtle}>Выберите стресс и две даты в хронологическом порядке.</p>}
      {series.missing_dates.length > 0 && <p className={p.subtle}>
        Срезы без оценки: {series.missing_dates.map(formatDate).join(', ')}.
      </p>}
    </section>
    {path && !data && !error && <p role="status">{request.method === 'model'
      ? 'Рассчитываем вклады TreeSHAP…' : 'Рассчитываем вклады Шепли…'}</p>}
    {error && <LoadError error={error} retry={retry} />}
    {monthly && <PeriodResult key={context} result={monthly} current={Boolean(data)}
      monthly={<Monthly result={monthly} select={select} />} />}
  </>;
}

function SourceSeries({ sources, portfolio, initialSeries, initial, portfolioControl }: {
  sources: AnalysisSources; portfolio: string; initialSeries?: string; initial: Partial<Selection>; portfolioControl: ReactNode;
}) {
  const [choice, setChoice] = useState(initialSeries);
  const series = sources.series.find(({ id }) => id === choice) ?? sources.series[0];
  const model = sources.portfolios.some(({ id, model }) => id === portfolio && model);
  const sourceControls = <>
    {portfolioControl}
    {series && (
      <label>Кривые и сценарии<select value={series?.id} onChange={(event) => setChoice(event.target.value)}>
        {sources.series.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
      </select></label>
    )}
  </>;
  return series && series.dates.length >= 2 && Object.keys(series.scenarios).length > 0
    ? <AnalysisControls key={series.id} portfolio={portfolio} series={series} model={model} initial={initial} sources={sourceControls} />
    : <section className={p.panel}>
      <div className={p.fieldsRow}>{sourceControls}</div>
      <p>В этой истории пока нет двух сопоставимых срезов со стресс-оценками.</p>
    </section>;
}

export default function DnpvAnalysis({ portfolio: initialPortfolio, series, scenario, before, after }: {
  portfolio?: string; series?: string; scenario?: string; before?: string; after?: string;
}) {
  const [portfolio, setPortfolio] = useState(initialPortfolio ?? demoPortfolio);
  const source = useCase1Resource<AnalysisSources>(`${analysisPath}/sources?portfolio=${encodeURIComponent(portfolio)}`);
  const portfolios = (source.data ?? source.previous?.data)?.portfolios ?? [];
  const portfolioControl = portfolios.length > 0 && <label>Портфель
    <select value={portfolio} onChange={(event) => setPortfolio(event.target.value)}>
      {portfolios.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
    </select>
  </label>;
  return <div className={p.layout}>
    <h1 className={s.title}>Факторный анализ dNPV</h1>
    {!source.data && portfolioControl && <section className={p.panel}><div className={p.fieldsRow}>{portfolioControl}</div></section>}
    {!source.data && !source.error && <p role="status">Загружаем историю срезов…</p>}
    {source.error && <LoadError error={source.error} retry={source.retry} />}
    {source.data && <SourceSeries key={portfolio} sources={source.data} portfolio={portfolio} portfolioControl={portfolioControl}
      initialSeries={series} initial={{ scenario, before, after }} />}
  </div>;
}
