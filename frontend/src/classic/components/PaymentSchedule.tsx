import { tenorLabel } from '../../domain/tenor';
import { useState } from 'react';
import { formatDate, formatPercent, formatRub, formatSignedRub } from '../../domain/sensitivity';
import type { DiscountCurve, PaymentDiscount, PaymentRow } from '../../domain/sensitivity';
import s from '../App.module.css';
import d from '../DealSensitivity.module.css';

const fraction = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 6 });
const factor = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 6, maximumFractionDigits: 10 });

function money(value: string | undefined) {
  return value === undefined ? '—' : formatRub(Number(value));
}

export default function PaymentSchedule({ payments, label, curve, baseCurveId, dayCount, discounts }: {
  payments: PaymentRow[] | undefined;
  label: string;
  curve: DiscountCurve;
  baseCurveId: string;
  dayCount: string | undefined;
  discounts: Record<string, PaymentDiscount> | undefined;
}) {
  const [expanded, setExpanded] = useState(false);
  const compareWithBase = curve.id !== baseCurveId;

  return <details className={d.paymentDrawer} onToggle={(event) => setExpanded(event.currentTarget.open)}>
    <summary className={d.paymentSummary}>
      График платежей
      <span className={d.paymentContext}>
        {label}{payments && ` · ${payments.length.toLocaleString('ru-RU')}`}
      </span>
    </summary>
    {expanded && (payments?.length
      ? <div className={d.paymentViewport} role="region" aria-label={`График платежей · ${label} · ${curve.name}`} tabIndex={0}>
        <table className={d.paymentTable}>
          <caption className={d.paymentCaption}>{curve.name}{dayCount && ` · Проценты ${dayCount}`}</caption>
          <thead><tr>
            <th scope="col">Дата платежа</th>
            <th scope="col">Начало начисления</th>
            <th scope="col">Дней начисления</th>
            <th scope="col">Доля года<br />для процентов</th>
            <th scope="col">Остаток до<br />платежа, ₽</th>
            <th scope="col">Тело, ₽</th>
            <th scope="col">Проценты, ₽</th>
            <th scope="col">Платёж, ₽</th>
            <th scope="col">Остаток после<br />платежа, ₽</th>
            <th scope="col" className={d.discountColumn}>Дней от даты<br />оценки</th>
            <th scope="col">Бакет</th>
            <th scope="col">Тенор DF,<br />лет</th>
            <th scope="col">Ставка<br />дисконтирования</th>
            <th scope="col">Дисконт-фактор</th>
            {compareWithBase && <th scope="col">PV на базовой,<br />₽</th>}
            <th scope="col">PV платежа, ₽</th>
            {compareWithBase && <th scope="col">ΔPV к базовой,<br />₽</th>}
          </tr></thead>
          <tbody>{payments.map((row, index) => {
            const discount = discounts?.[row.date];
            const pv = row.pv?.[curve.id];
            const basePv = row.pv?.[baseCurveId];
            return <tr key={`${row.date}-${index}`}>
              <th scope="row"><time dateTime={row.date}>{formatDate(row.date)}</time></th>
              <td>{row.accrual_start ? formatDate(row.accrual_start) : '—'}</td>
              <td>{row.accrual_days ?? '—'}</td>
              <td>{row.accrual_fraction === undefined ? '—' : fraction.format(row.accrual_fraction)}</td>
              <td>{money(row.opening_balance)}</td>
              <td>{money(row.principal)}</td>
              <td>{money(row.interest)}</td>
              <td>{money(row.cashflow)}</td>
              <td>{money(row.balance)}</td>
              <td className={d.discountColumn}>{row.days_to_payment ?? '—'}</td>
              <td>{discount?.bucket ? tenorLabel(discount.bucket) : '—'}</td>
              <td>{discount ? fraction.format(discount.tenor) : '—'}</td>
              <td>{discount ? formatPercent(discount.rate) : '—'}</td>
              <td>{discount ? factor.format(Number(discount.factor)) : '—'}</td>
              {compareWithBase && <td>{money(basePv)}</td>}
              <td>{money(pv)}</td>
              {compareWithBase && <td>{pv === undefined || basePv === undefined
                ? '—' : formatSignedRub(Number(pv) - Number(basePv))}</td>}
            </tr>;
          })}</tbody>
        </table>
      </div>
      : <p className={s.notice}>{payments ? 'В этом графике нет будущих платежей.' : 'В результате расчёта нет построчных данных.'}</p>)}
  </details>;
}
