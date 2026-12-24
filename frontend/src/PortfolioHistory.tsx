import SelectField from './components/SelectField';
import { useEffect } from 'react';
import type { ReactNode } from 'react';
import { ChevronRight } from 'lucide-react';
import HistoryChart from './components/PortfolioHistoryChart';
import type { ReportAssistantContext } from './data/assistant';
import { dynamicsHash } from './data/case1';
import type { HistorySeries, PortfolioHistoryData } from './data/case1';
import { currencyAmount, displayCurveName, displayCurveSeries, displayPortfolioName } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

function SeriesHistory({ series, portfolio, scenario, before, after, onAssistantHistory }: {
  series: HistorySeries; portfolio: string; scenario?: string; before: string; after: string;
  onAssistantHistory: ReportAssistantContext;
}) {
  const stress = scenario && series.scenarios[scenario] && series.points.some((point) => point.stresses[scenario] !== undefined)
    ? scenario : undefined;
  const metric = stress ? 'dNPV' : 'PV будущих потоков';
  useEffect(() => {
    if (!series.points.some(({ report_date }) => report_date === before)
      || !series.points.some(({ report_date }) => report_date === after)) return;
    onAssistantHistory({
      history_series_id: series.id, history_scenario: stress ?? 'base',
      history_before: before, history_after: after,
    });
    return () => onAssistantHistory(null);
  }, [series, stress, before, after, onAssistantHistory]);

  const dates = new Map(series.points.map((point) => [point.report_date, point]));
  const values = [...dates.keys(), ...series.missing_dates].sort().map((date) => {
    const point = dates.get(date);
    return {
      date, point, value: (stress ? point?.stresses[stress] : point?.base) ?? null,
      selected: Boolean(point && (date === before || date === after)),
    };
  });

  return <>
    <h3 className={layout.chartTitle}>{stress ? `dNPV · ${displayCurveName(series.scenarios[stress]!)}` : metric}</h3>
    <div className={p.historyChart}>
      <HistoryChart points={values} metric={metric} currency={series.currency} />
    </div>
    <details>
      <summary className={`${s.actionLink} ${layout.historyToggle}`}>
        <ChevronRight size={15} aria-hidden="true" />Оценки по датам
      </summary>
      <div className={p.tableScroll} role="region" aria-label="Оценки по отчётным датам" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Отчётная дата</th><th scope="col">{metric}</th>
            <th scope="col">Дата кривых</th><th scope="col">Расчёт</th></tr></thead>
          <tbody>{values.map(({ point, date, value }) => <tr key={date}>
            <th scope="row">{formatDate(date)}</th>
            <td>{value === null ? 'Нет оценки' : currencyAmount(value, series.currency)}</td>
            <td>{point ? formatDate(point.curve_date) : '—'}</td>
            <td>{point ? <a className={p.download} href={dynamicsHash(point.run, portfolio, stress)}
              aria-label={`Открыть расчёт среза на ${formatDate(date)}`}>Открыть</a> : '—'}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>
  </>;
}

export default function PortfolioHistory({
  history, portfolio, series, scenario, before, after, fallback, metric, onSeries, onAssistantHistory,
}: {
  history?: PortfolioHistoryData; portfolio?: string; series?: HistorySeries; scenario?: string;
  before: string; after: string; fallback?: ReactNode; metric?: string;
  onSeries: (series: string) => void; onAssistantHistory: ReportAssistantContext;
}) {
  const available = history?.portfolios ?? [];
  const portfolios = portfolio && history && !available.includes(portfolio) ? [...available, portfolio] : available;
  const seriesOptions = history?.series ?? [];
  if (!portfolios.length && !fallback) return null;

  return <section className={p.panel} aria-labelledby="portfolio-history">
    <header className={layout.pageHeader}>
      <h2 id="portfolio-history" tabIndex={-1} className={s.sectionTitle}>
        {series || !fallback ? 'История портфеля' : 'Сравнение двух дат'}
      </h2>
      <div className={p.fieldsRow}>
        {portfolios.length > 0 && <SelectField aria-label="Портфель" value={portfolio ?? ''} onValueChange={(value) => {
          window.location.hash = dynamicsHash(undefined, value);
        }}>
          <option value="" disabled>Выберите портфель</option>
          {portfolios.map((id) => <option key={id} value={id}>{displayPortfolioName(id)}</option>)}
        </SelectField>}
        {series && seriesOptions.length > 1 && <SelectField aria-label="Серия оценок" value={series.id} onValueChange={onSeries}>
          {seriesOptions.map((item, index) => {
            const scope = item.points.at(-1)?.report_date;
            return <option key={item.id} value={item.id}>
              {displayCurveSeries(item.id, item.scenarios[item.id.split(':').at(-1) ?? ''] ?? 'Кривые дисконтирования', index)}{scope ? ` · до ${formatDate(scope)}` : ''}
            </option>;
          })}
        </SelectField>}
      </div>
    </header>
    {series && portfolio ? <SeriesHistory series={series} portfolio={portfolio} scenario={scenario}
      before={before} after={after} onAssistantHistory={onAssistantHistory} /> : <>
      {portfolio && !series && <p className={layout.context}>Для этого портфеля пока нет рассчитанной истории.</p>}
      {fallback && <div>
        <h3 className={layout.chartTitle}>{metric === 'dNPV' ? 'dNPV на отчётные даты' : 'PV будущих потоков'}</h3>
        {fallback}
      </div>}
    </>}
  </section>;
}
