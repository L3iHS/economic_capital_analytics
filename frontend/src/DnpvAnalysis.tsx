import SelectField from './components/SelectField';
import WaterfallChart from './components/WaterfallChart';
import { useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { ReportAssistantContext } from './data/assistant';
import { analysisPath, demoPortfolio, factorLabel, productLabel } from './data/dnpvAnalysis';
import type { AnalysisResult, AnalysisSeries, AnalysisSources, Method, ModelQuality } from './data/dnpvAnalysis';
import { runPath } from './data/case1';
import type { Run } from './data/case1';
import { scenarioForRun, workspaceHash } from './data/portfolioContext';
import type { AnalysisSelection, PortfolioContext } from './data/portfolioContext';
import { useCase1Resource } from './data/useCase1Resource';
import { displayCurveName, displayCurveSeries, displayPortfolioName, rub, signedRub } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import { LoadError } from './PortfolioTables';
import DnpvBreakdown from './DnpvBreakdown';
import s from './App.module.css';
import a from './DnpvAnalysis.module.css';
import p from './SyntheticPortfolio.module.css';

type Selection = { scenario: string; before: string; after: string; method: Method };
type Apply = (selection: AnalysisSelection, method: Method) => void;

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

function PeriodResult({ result, monthly }: { result: AnalysisResult; monthly: ReactNode }) {
  const value = result.selected;
  const entries = Object.entries(value.contributions);
  const period = `${value.before}:${value.after}`;
  const [selection, setSelection] = useState<{ period: string; factor: string }>();
  const factor = (selection?.period === period ? selection.factor : entries[0]?.[0]) ?? '';
  const setFactor = (factor: string) => setSelection({ period, factor });
  const factors = entries.map(([key, amount]) => ({ key, name: factorLabel(key), amount }));
  const chart = useMemo(() => ({
    metric: { id: 'dnpv', name: 'dNPV', unit: '₽' },
    values: { before: Number(value.dnpv_before), after: Number(value.dnpv_after) },
    factors: Object.entries(value.contributions).filter(([, amount]) => Number(amount) !== 0)
      .map(([key, amount]) => ({ id: key, name: factorLabel(key), value: Number(amount), description: '' })),
    residual: Number(value.residual) + Number(value.rounding),
    attribution: { status: 'available', reason: null } as const,
  }), [value]);
  const interactions = value.interactions.filter(({ contribution }) => Number(contribution) !== 0)
    .map(({ factors, contribution }) => ({
      key: factors.join('/'), name: factors.map(factorLabel).join(' × '), amount: contribution,
    }));
  const schedule = value.schedule_drivers;
  return <>
    <section key={period} className={p.panel} aria-label="Изменение dNPV за период">
      <h2 className={s.sectionTitle}>Изменение dNPV за период</h2>
      <dl className={p.metrics}>
        <div><dt>dNPV на {formatDate(value.before)}</dt><dd>{signedRub(value.dnpv_before)}</dd></div>
        <div><dt>dNPV на {formatDate(value.after)}</dt><dd>{signedRub(value.dnpv_after)}</dd></div>
        <div><dt>Расчётный ΔdNPV</dt><dd>{signedRub(value.delta)}</dd></div>
        {value.predicted_delta !== undefined && <>
          <div><dt>ΔdNPV по модели с учётом состава</dt><dd>{signedRub(value.predicted_delta)}</dd></div>
          <div><dt>Необъяснённый остаток</dt><dd>{signedRub(value.residual)}</dd></div>
        </>}
      </dl>
      <div className={a.waterfallLayout}>
        <section className={a.chartPanel} aria-labelledby="factors-waterfall">
          <h3 id="factors-waterfall" className={s.sectionTitle}>Разложение изменения dNPV</h3>
          <div className={a.chart}><WaterfallChart result={chart} selectedKey={`factor:${factor}`}
            onSelect={(key) => { if (key.startsWith('factor:')) setFactor(key.slice(7)); }} /></div>
        </section>
        <section aria-label="Факторы">
          <ContributionBars title="Вклады факторов" label="Фактор" rows={factors} selected={factor} onSelect={setFactor} />
          {Number(value.rounding) !== 0 && <p className={p.subtle}>Округление {signedRub(value.rounding)}</p>}
        </section>
      </div>
      <div className={a.comparison}>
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
    </section>
    {monthly}
    <details key={`deals:${period}`} className={p.panel}>
      <summary className={p.sectionToggle}>Вклад по видам сделок и договорам</summary>
      <div className={p.fieldsRow}>
        <label>Фактор для детализации
          <SelectField value={factor} onValueChange={setFactor}>
            {entries.map(([key]) => <option value={key} key={key}>{factorLabel(key)}</option>)}
          </SelectField>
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
    </details>
    {value.quality && <Quality quality={value.quality} holdout={value.holdout} />}
  </>;
}

function Monthly({ result, select }: { result: AnalysisResult; select: (before: string, after: string) => void }) {
  const [focus, setFocus] = useState('');
  const factors = Object.keys(result.selected.contributions);
  return <section className={p.panel} aria-label="Факторы по месяцам">
    <h2 className={s.sectionTitle}>Факторы по месяцам</h2>
    <div className={p.fieldsRow}><label>Вклад в таблице
      <SelectField value={focus} onValueChange={setFocus}>
        <option value="">Крупнейший фактор месяца</option>
        {factors.map((key) => <option key={key} value={key}>{factorLabel(key)}</option>)}
      </SelectField></label>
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

function AnalysisControls({ portfolio, series, model, initial, sources, onApply, reportAssistantContext }: {
  portfolio: string; series: AnalysisSeries; model: boolean; initial: Partial<Selection>; sources: ReactNode; onApply: Apply;
  reportAssistantContext: ReportAssistantContext;
}) {
  const scenarios = Object.entries(series.scenarios);
  const [draft, setDraft] = useState<Selection>(() => ({
    scenario: initial.scenario
      ? Object.hasOwn(series.scenarios, initial.scenario) ? initial.scenario : ''
      : scenarios[0]?.[0] ?? '',
    before: initial.before ?? series.dates.at(-2) ?? '',
    after: initial.after ?? series.dates.at(-1) ?? '',
    method: model && initial.method === 'model' ? 'model' : 'direct',
  }));
  const [request] = useState(draft);
  const validDates = ({ before, after }: Selection) => before < after && series.dates.includes(before) && series.dates.includes(after);
  const valid = Boolean(draft.scenario && validDates(draft));
  const path = request.scenario && validDates(request)
    ? `${analysisPath}?` + new URLSearchParams({ ...request, portfolio, series_id: series.id }) : null;
  const { data, error, retry } = useCase1Resource<AnalysisResult>(path);
  const scenarioLabel = series.scenarios[request.scenario];
  useEffect(() => {
    reportAssistantContext({
      portfolio_id: portfolio, series_id: series.id, scenario: request.scenario || undefined,
      before: request.before || undefined, after: request.after || undefined, method: request.method,
    }, scenarioLabel && displayCurveName(scenarioLabel));
    return () => reportAssistantContext(null);
  }, [portfolio, series.id, request, scenarioLabel, reportAssistantContext]);
  function apply({ scenario, before, after, method }: Selection) {
    onApply({ portfolio, series: series.id, scenario, before, after }, method);
  }
  return <>
    <section className={p.panel} aria-labelledby="factor-filters">
      <h2 className={s.sectionTitle} id="factor-filters">Параметры анализа</h2>
      <form className={`${p.fieldsRow} ${p.search}`} onSubmit={(event) => { event.preventDefault(); if (valid) apply(draft); }}>
        {sources}
        <label>Метод расчёта<SelectField value={draft.method} onValueChange={(value) =>
          setDraft({ ...draft, method: value as Method })}>
          <option value="direct">Значения Шепли</option>
          {model && <option value="model">CatBoost + TreeSHAP</option>}
        </SelectField></label>
        <label>Стресс-сценарий<SelectField aria-label="Стресс-сценарий" value={draft.scenario} onValueChange={(value) => setDraft({ ...draft, scenario: value })}>
          <option value="" disabled>Выберите стресс</option>
          {scenarios.map(([key, label]) => <option key={key} value={key}>{displayCurveName(label)}</option>)}
        </SelectField></label>
        <label>Первая дата<SelectField aria-label="Первая дата" value={draft.before}
          onValueChange={(value) => setDraft({ ...draft, before: value })}>
          {!series.dates.includes(draft.before) && <option value={draft.before}>{draft.before ? `${formatDate(draft.before)} · нет оценки` : 'Выберите дату'}</option>}
          {series.dates.map((date) => <option key={date} value={date}>{formatDate(date)}</option>)}
        </SelectField></label>
        <label>Вторая дата<SelectField aria-label="Вторая дата" value={draft.after}
          onValueChange={(value) => setDraft({ ...draft, after: value })}>
          {!series.dates.includes(draft.after) && <option value={draft.after}>{draft.after ? `${formatDate(draft.after)} · нет оценки` : 'Выберите дату'}</option>}
          {series.dates.map((date) => <option key={date} value={date}>{formatDate(date)}</option>)}
        </SelectField></label>
        <button className={p.submit} disabled={!valid}>Рассчитать</button>
      </form>
      {!valid && <p className={p.subtle}>Выберите стресс и две даты в хронологическом порядке.</p>}
      {series.missing_dates.length > 0 && <p className={p.subtle}>
        Срезы без оценки: {series.missing_dates.map(formatDate).join(', ')}.
      </p>}
    </section>
    {path && !data && !error && <p role="status">{request.method === 'model'
      ? 'Рассчитываем вклады TreeSHAP…' : 'Рассчитываем вклады Шепли…'}</p>}
    {error && <LoadError error={error} retry={retry} />}
    {data && <PeriodResult result={data} monthly={<Monthly result={data}
      select={(before, after) => apply({ ...request, before, after })} />} />}
  </>;
}

function SourceSeries({ sources, portfolio, context, method, portfolioControl, onApply, reportAssistantContext }: {
  sources: AnalysisSources; portfolio: string; context: PortfolioContext; method: Method;
  portfolioControl: ReactNode; onApply: Apply;
  reportAssistantContext: ReportAssistantContext;
}) {
  const [choice, setChoice] = useState(context.series);
  const series = choice ? sources.series.find(({ id }) => id === choice) : sources.series[0];
  const model = sources.portfolios.some(({ id, model }) => id === portfolio && model);
  const initial = choice === context.series ? { ...context, method } : { scenario: context.scenario, method };
  const sourceControls = <>
    {portfolioControl}
    {sources.series.length > 0 && (
      <label>Кривые и сценарии<SelectField value={series?.id ?? ''} onValueChange={setChoice}>
        {!series && <option value="" disabled>Выберите доступную серию</option>}
        {sources.series.map(({ id, label }, index, items) => <option key={id} value={id}>
          {displayCurveSeries(id, label, items.length > 1 ? index : undefined)}
        </option>)}
      </SelectField></label>
    )}
  </>;
  return series && series.dates.length >= 2 && Object.keys(series.scenarios).length > 0
    ? <AnalysisControls key={series.id} portfolio={portfolio} series={series} model={model} initial={initial}
      sources={sourceControls} onApply={onApply} reportAssistantContext={reportAssistantContext} />
    : <>
      <section className={p.panel}>
        <div className={p.fieldsRow}>{sourceControls}</div>
        <p>В этой серии пока нет двух сопоставимых срезов со стресс-оценками.</p>
      </section>
      {context.run && <RunFactors context={context} />}
    </>;
}

function RunFactors({ context }: { context: PortfolioContext }) {
  const { run: id } = context;
  const { data: run, error, retry } = useCase1Resource<Run>(id ? runPath(id) : null);
  if (error) return <LoadError error={error} retry={retry} />;
  if (!run) return <p role="status">Загрузка расчёта…</p>;
  const scenario = context.scenario ?? scenarioForRun(run);
  const change = scenario ? run.summary?.dnpv?.[scenario] : undefined;
  const label = scenario && (run.summary?.market?.scenarios ?? run.summary?.curve_source?.scenarios)?.[scenario];
  return change ? <DnpvBreakdown change={change} label={label || 'Выбранный стресс'} parameters={run.parameters} />
    : <section className={p.panel}>
      <p>Для выбранной кривой нет dNPV. Выберите стресс в обзоре.</p>
      <a className={p.download} href={workspaceHash('npv', context)}>К обзору</a>
    </section>;
}

export default function DnpvAnalysis({ context, method, onApply, onPortfolio, reportAssistantContext }: {
  context: PortfolioContext; method: string | null; onApply: Apply; onPortfolio: (id: string) => void;
  reportAssistantContext: ReportAssistantContext;
}) {
  const portfolio = context.portfolio ?? (context.run ? undefined : demoPortfolio);
  const source = useCase1Resource<AnalysisSources>(portfolio
    ? `${analysisPath}/sources?portfolio=${encodeURIComponent(portfolio)}` : null);
  const portfolios = (source.data ?? source.previous?.data)?.portfolios ?? [];
  const portfolioControl = portfolios.length > 0 && <label>Портфель
    <SelectField aria-label="Портфель" value={portfolio} onValueChange={onPortfolio}>
      {portfolios.map(({ id, label }) => <option key={id} value={id}>{displayPortfolioName(id, label)}</option>)}
    </SelectField>
  </label>;
  return <div className={p.layout}>
    <h1 className={s.title}>Факторы dNPV</h1>
    {!portfolio && <>
      <RunFactors context={context} />
      <a className={p.download} href={workspaceHash('dnpv-factors', { portfolio: demoPortfolio })}>Пример факторного анализа</a>
    </>}
    {!source.data && portfolioControl && <section className={p.panel}><div className={p.fieldsRow}>{portfolioControl}</div></section>}
    {portfolio && !source.data && !source.error && <p role="status">Загружаем историю срезов…</p>}
    {source.error && <LoadError error={source.error} retry={source.retry} />}
    {portfolio && source.data && <SourceSeries sources={source.data} portfolio={portfolio} portfolioControl={portfolioControl}
      context={context} method={method === 'model' ? 'model' : 'direct'} onApply={onApply}
      reportAssistantContext={reportAssistantContext} />}
  </div>;
}
