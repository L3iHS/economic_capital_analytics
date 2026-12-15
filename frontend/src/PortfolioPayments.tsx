import TermPayments from './components/TermPayments';
import SelectField from './components/SelectField';
import { useState } from 'react';
import MonthlyPaymentsChart from './components/MonthlyPaymentsChart';
import type { PaymentPeriod, PaymentTotals, Run } from './data/case1';
import type { usePortfolioPayments } from './data/usePortfolioPayments';
import { currencyAmount } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import { LoadError, ReportDateSelect } from './PortfolioTables';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

const monthFormat = new Intl.DateTimeFormat('ru-RU', { month: 'short', year: 'numeric', timeZone: 'UTC' });

function TotalsRow({ label, totals, currency }: { label: string; totals: PaymentTotals; currency: string }) {
  return <tr>
    <th scope="row">{label}</th>
    <td>{currencyAmount(totals.principal, currency)}</td>
    <td>{currencyAmount(totals.interest, currency)}</td>
    <td>{currencyAmount(totals.cashflow, currency)}</td>
  </tr>;
}

export default function PortfolioPayments({ run, period, onPeriod, payments }: {
  run: Run; period: PaymentPeriod; onPeriod: (period: PaymentPeriod) => void;
  payments: ReturnType<typeof usePortfolioPayments>;
}) {
  const [view, setView] = useState<'chart' | 'table' | 'terms'>('chart');
  const { data, error, retry, overview, setCurrency } = payments;
  const active = view === 'terms' && !overview?.terms?.length ? 'chart' : view;
  const months = overview?.months.map(({ month }) => monthFormat.format(new Date(`${month}-01T00:00:00Z`)));
  const hasPayments = overview && (overview.later.payment_count > 0 || overview.months.some((month) => month.payment_count));

  return <section className={p.panel} aria-labelledby="portfolio-payments" aria-busy={!data && !error}>
    <div className={layout.pageHeader}>
      <h2 className={s.sectionTitle} id="portfolio-payments" tabIndex={-1}>Платежи портфеля</h2>
      {hasPayments && <div className={layout.segment} role="group" aria-label="Вид платежей портфеля">
        <button type="button" aria-pressed={active === 'chart'} onClick={() => setView('chart')}>График</button>
        <button type="button" aria-pressed={active === 'table'} onClick={() => setView('table')}>Таблица</button>
        {!!overview.terms?.length && <button type="button" aria-pressed={active === 'terms'}
          onClick={() => setView('terms')}>По срокам</button>}
      </div>}
    </div>
    <div className={p.fieldsRow}>
      <ReportDateSelect run={run} period={period} onChange={onPeriod} />
      {data && overview && data.currencies.length > 1 && <label>Валюта
        <SelectField value={overview.currency} onValueChange={setCurrency}>
          {data.currencies.map(({ currency }) => <option key={currency} value={currency}>{currency}</option>)}
        </SelectField>
      </label>}
    </div>
    {error && <LoadError error={error} retry={retry} />}
    {!data && !error && <p role="status">Загрузка сводки платежей…</p>}
    {data && overview && months && (hasPayments ? <>
      {active === 'terms' ? <TermPayments overview={overview} />
        : <p className={p.subtle}>Платежи после {formatDate(data.report_date)} по месяцам. «Далее» включает все последующие платежи.</p>}
      {active === 'chart' && <div className={p.monthlyChart}>
        <MonthlyPaymentsChart months={months} currency={overview.currency}
          principal={overview.months.map((month) => Number(month.principal))}
          interest={overview.months.map((month) => Number(month.interest))} />
      </div>}
      {active === 'table' && <div className={p.tableScroll} role="region" aria-label="Помесячная сводка платежей" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Период</th><th scope="col">Тело долга</th>
            <th scope="col">Проценты</th><th scope="col">Всего</th></tr></thead>
          <tbody>{overview.months.map((month, index) => <TotalsRow key={month.month} label={months[index] ?? month.month}
            totals={month} currency={overview.currency} />)}
          <TotalsRow label="Далее" totals={overview.later} currency={overview.currency} /></tbody>
        </table>
      </div>}
    </> : <p>На эту отчётную дату будущих платежей нет.</p>)}
  </section>;
}
