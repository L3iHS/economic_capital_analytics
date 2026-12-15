import type { PortfolioPaymentOverview } from '../data/case1';
import { currencyAmount } from '../domain/portfolio';
import { formatDate } from '../domain/sensitivity';
import { tenorLabel } from '../domain/tenor';
import p from '../SyntheticPortfolio.module.css';

export default function TermPayments({ overview }: { overview: PortfolioPaymentOverview['currencies'][number] }) {
  const { currency, terms } = overview;
  if (!terms?.length) return null;
  return <div className={p.tableScroll} role="region" aria-label="Платежи по срокам кривой" tabIndex={0}>
    <table>
      <thead><tr><th scope="col">Интервал</th><th scope="col">До включительно</th>
        <th scope="col">Тело долга</th><th scope="col">Проценты</th><th scope="col">Всего</th></tr></thead>
      <tbody>{terms.map((row, i) => {
        const previous = terms[i - 1]?.label;
        const start = previous ? tenorLabel(previous) : '0';
        return <tr key={row.end ?? 'later'}>
          <th scope="row">{row.label ? `${start} – ${tenorLabel(row.label)}` : `Свыше ${start}`}</th>
          <td>{row.end ? formatDate(row.end) : '—'}</td>
          <td>{currencyAmount(row.principal, currency)}</td>
          <td>{currencyAmount(row.interest, currency)}</td>
          <td>{currencyAmount(row.cashflow, currency)}</td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}
