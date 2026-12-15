import { useState } from 'react';
import { ArrowUpRight, ChartSpline, RefreshCw } from 'lucide-react';
import { useCase1Resource } from '../data/useCase1Resource';
import { formatDate } from '../domain/sensitivity';
import { tenorLabel } from '../domain/tenor';
import SelectField from './SelectField';
import s from '../App.module.css';
import p from '../SyntheticPortfolio.module.css';
import styles from './CurvePreview.module.css';

interface Snapshot {
  date: string;
  quote_time: string;
  terms: { label: string; end: string }[];
  curves: { id: string; name: string; rates: string[]; factors: string[] }[];
}

const percent = new Intl.NumberFormat('ru-RU', { style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 4 });
const factor = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 6, maximumFractionDigits: 8 });

function Quotes({ snapshots }: { snapshots: Snapshot[] }) {
  const [day, setDay] = useState('');
  const [scenario, setScenario] = useState('');
  const snapshot = snapshots.find((item) => item.date === day) ?? snapshots[0];
  if (!snapshot) return null;
  const [base, ...stresses] = snapshot.curves;
  const stress = stresses.find((item) => item.id === scenario) ?? stresses[0];
  if (!base || !stress) return null;
  return <>
    <div className={p.actions}>
      {snapshots.length > 1
        ? <SelectField aria-label="Дата кривой" value={snapshot.date} onValueChange={setDay}>
          {snapshots.map((item) => <option key={item.date} value={item.date}>{formatDate(item.date)}</option>)}
        </SelectField>
        : <time dateTime={snapshot.date}>{formatDate(snapshot.date)}</time>}
      <SelectField aria-label="Стресс для сравнения" value={stress.id} onValueChange={setScenario}>
        {stresses.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </SelectField>
      <span>Котировка в {snapshot.quote_time.slice(0, 8)}</span>
    </div>
    <div className={p.tableScroll} role="region" aria-label="Кривые MOEX по срокам" tabIndex={0}>
      <table>
        <thead><tr><th scope="col">Срок</th><th scope="col">До включительно</th>
          <th scope="col">База</th><th scope="col">Стресс</th>
          <th scope="col">DF базы</th><th scope="col">DF стресса</th></tr></thead>
        <tbody>{snapshot.terms.map(({ label, end }, i) => <tr key={end}>
          <th scope="row">{tenorLabel(label)}</th><td>{formatDate(end)}</td>
          <td>{percent.format(Number(base.rates[i]))}</td><td>{percent.format(Number(stress.rates[i]))}</td>
          <td>{factor.format(Number(base.factors[i]))}</td><td>{factor.format(Number(stress.factors[i]))}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p className={p.subtle}>DF — коэффициент дисконтирования. Обновление котировок не меняет сохранённые расчёты.</p>
  </>;
}

export default function CurvePreview({ before, after }: { before: string; after: string }) {
  const [open, setOpen] = useState(false);
  const params = new URLSearchParams();
  if (before) params.set('before_date', before);
  if (after) params.set('after_date', after);
  const invalid = before && after && before >= after;
  const path = open && params.size && !invalid ? `/api/curves/preview?${params}` : null;
  const { data, error, retry } = useCase1Resource<{ snapshots: Snapshot[] }>(path);

  return <div className={styles.preview}>
    <div className={p.actions}>
      <button type="button" className={s.actionLink} aria-expanded={open} onClick={() => setOpen(!open)}>
        <ChartSpline size={15} aria-hidden="true" />Кривые MOEX
      </button>
      <a className={s.actionLink} href="/api/curves/dashboard" target="_blank" rel="noreferrer">
        IRRBB Monitor <ArrowUpRight size={15} aria-hidden="true" />
      </a>
      {path && <button type="button" className={s.actionLink} disabled={!data && !error} onClick={retry}>
        <RefreshCw size={14} aria-hidden="true" />Обновить
      </button>}
    </div>
    {open && <>
      {!params.size ? <p className={p.subtle}>Укажите одну или обе даты срезов выше. Для просмотра кривых файлы не нужны.</p>
        : invalid ? <p role="alert">Вторая дата должна быть позже первой.</p>
        : error ? <p role="alert">{error}</p>
        : !data && <p role="status">Загружаем кривые…</p>}
      <Quotes snapshots={data?.snapshots ?? []} />
    </>}
  </div>;
}
