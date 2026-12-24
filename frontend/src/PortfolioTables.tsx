import SelectField from './components/SelectField';
import { ArrowLeft, ArrowRight } from 'lucide-react';
import type { Change, Deal, DnpvChange, PaymentPeriod, ReportDates, Run } from './data/case1';
import { availableEffects, rub, signedRub } from './domain/portfolio';
import { formatDate } from './domain/sensitivity';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';

export function Effects({ change, market }: { change: Change; market: boolean }) {
  return <dl className={p.metrics}>
    {availableEffects(change, market).map(([key, label]) =>
      <div key={key}><dt>{label}</dt><dd>{signedRub(change[key] ?? '0')}</dd></div>)}
  </dl>;
}

export function DnpvMetrics({ change, parameters }: { change: DnpvChange; parameters: ReportDates }) {
  return <dl className={p.metrics}>
    <div><dt>dNPV на {formatDate(parameters.before_date)}</dt><dd>{signedRub(change.before)}</dd></div>
    <div><dt>dNPV на {formatDate(parameters.after_date)}</dt><dd>{signedRub(change.after)}</dd></div>
    <div><dt>ΔdNPV</dt><dd>{signedRub(change.delta)}</dd></div>
  </dl>;
}

export function ReportDateSelect({ run, period, onChange }: {
  run: Run; period: PaymentPeriod; onChange: (period: PaymentPeriod) => void;
}) {
  return <label>Отчётная дата<SelectField value={period} onValueChange={(value) =>
    onChange(value === 'before' ? 'before' : 'after')}>
    <option value="after">{formatDate(run.parameters.after_date)}</option>
    <option value="before">{formatDate(run.parameters.before_date)}</option>
  </SelectField></label>;
}

export function DealTable({ deals, scenario, stress, selected, onSelect }: {
  deals: Deal[]; scenario: string; stress?: string; selected?: string; onSelect: (id: string) => void;
}) {
  return <div className={p.tableScroll} role="region" aria-label="Таблица сделок" tabIndex={0}>
    <table>
      <thead><tr>
        <th scope="col">Сделка</th><th scope="col">PV до</th><th scope="col">PV после</th>
        <th scope="col">ΔPV</th>{stress && <th scope="col">ΔdNPV</th>}<th scope="col">Остаток после</th>
      </tr></thead>
      <tbody>{deals.map((deal) => {
        const change = deal.scenarios?.[scenario] ?? deal;
        const dnpv = stress && deal.dnpv?.[stress];
        return <tr key={deal.deal_id}>
          <th scope="row"><button className={p.dealLink} type="button" aria-current={selected === deal.deal_id || undefined}
            onClick={() => onSelect(deal.deal_id)}>
            №{deal.deal_id}<span className={s.srOnly}> · показатели и график платежей</span>
          </button></th>
          <td>{rub(change.pv_before)}</td><td>{rub(change.pv_after)}</td>
          <td>{signedRub(change.delta_pv)}</td>{stress && <td>{dnpv ? signedRub(dnpv.delta) : '—'}</td>}
          <td>{rub(deal.principal_after)}</td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

export function PageControls({ offset, pageSize, count, total, kind, onChange }: {
  offset: number; pageSize: number; count: number; total: number;
  kind: 'платежей' | 'сделок'; onChange: (offset: number) => void;
}) {
  if (total <= pageSize) return null;
  return <div className={`${p.actions} ${p.pageControls}`} role="group" aria-label={`Страницы ${kind}`}>
    <span>{offset + 1}–{offset + count} из {total}</span>
    <button className={`${s.retryButton} ${p.pageButton}`} type="button" disabled={offset === 0}
      onClick={() => onChange(offset - pageSize)}>
      <ArrowLeft size={14} aria-hidden="true" />
      Предыдущая
    </button>
    <button className={`${s.retryButton} ${p.pageButton}`} type="button" disabled={offset + pageSize >= total}
      onClick={() => onChange(offset + pageSize)}>
      Следующая <ArrowRight size={14} aria-hidden="true" />
    </button>
  </div>;
}

export function LoadError({ error, retry }: { error: string; retry: () => void }) {
  return <p role="alert">{error}{' '}
    <button className={s.retryButton} type="button" onClick={retry}>Повторить загрузку</button>
  </p>;
}

function cents(amount: string) {
  const [whole, fraction = ''] = amount.split('.');
  return BigInt(whole + fraction.padEnd(2, '0'));
}

export function BalanceStatus({ total, contributions }: { total: string; contributions: string[] }) {
  const balanced = cents(total) === contributions.reduce((sum, amount) => sum + cents(amount), 0n);
  return <p className={balanced ? p.subtle : s.notice}>
    {balanced ? 'Сумма вкладов сходится с изменением.' : 'Сумма вкладов расходится с изменением.'}
  </p>;
}
