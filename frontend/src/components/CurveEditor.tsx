import { useId, useRef, useState } from 'react';
import { ChartSpline, Check, ChevronDown, Plus, RefreshCw, Save, Trash2 } from 'lucide-react';
import type { CustomSelection } from '../data/case1';
import { requestCase1 } from '../data/case1';
import { case1Error, useCase1Resource } from '../data/useCase1Resource';
import { fromBucket, fromMarket, toBuckets, unitNames } from '../domain/customCurves';
import type { Point, Row, SavedScenario, Scenario, Snapshot, Unit } from '../domain/customCurves';
import { formatDate } from '../domain/sensitivity';
import SelectField from './SelectField';
import s from '../App.module.css';
import p from '../SyntheticPortfolio.module.css';
import styles from './CurveEditor.module.css';

const endpoint = '/api/curves/custom';
const rate = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 8 });
const factor = new Intl.NumberFormat('ru-RU', { maximumSignificantDigits: 9 });
const defaultRows: Row[] = [
  { term: '1', unit: 'd', rate: '10', shock: '100' },
  { term: '3', unit: 'd', rate: '10', shock: '100' },
  { term: '7', unit: 'd', rate: '10', shock: '100' },
  { term: '1', unit: 'm', rate: '10', shock: '50' },
  { term: '3', unit: 'm', rate: '10', shock: '50' },
  { term: '30', unit: 'y', rate: '10', shock: '50' },
];

function MarketSource({ initialDate, copy }: { initialDate?: string; copy: (s: Snapshot, scenario: string) => void }) {
  const [day, setDay] = useState(initialDate ?? '');
  const [scenario, setScenario] = useState('');
  const { data, error, retry } = useCase1Resource<{ snapshots: Snapshot[] }>(
    day ? '/api/curves/preview?before_date=' + encodeURIComponent(day) : null);
  const snapshot = data?.snapshots[0];
  const choice = snapshot?.curves.find(c => c.id === scenario) ?? snapshot?.curves[0];
  return <div className={styles.source}>
    <label>Дата котировки<input type="date" value={day} max="9969-12-31" onChange={e => setDay(e.target.value)} /></label>
    {snapshot && choice && <>
      <label>Кривая для копирования<SelectField value={choice.id} onValueChange={setScenario}>
        {snapshot.curves.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
      </SelectField></label>
      <button className={s.actionLink} onClick={() => copy(snapshot, choice.id)}>Взять за основу</button>
    </>}
    {day && !error && !data && <span role="status">Загружаем котировки…</span>}
    {error && <><span role="alert">{error}</span><button className={s.actionLink} onClick={retry}>Повторить</button></>}
  </div>;
}

type EditorProps = { initialDate?: string; onSaved: (scenario: CustomSelection) => void };

function Editor({ initialDate, onSaved }: EditorProps) {
  const [source, setSource] = useState('manual');
  const [rows, setRows] = useState(defaultRows);
  const grid = useRef<HTMLDivElement>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const nameErrorId = useId();
  const [missingName, setMissingName] = useState(false);
  const [name, setName] = useState('');
  const [date, setDate] = useState(initialDate ?? '');
  const [points, setPoints] = useState<Point[]>();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [note, setNote] = useState('');
  const [saved, setSaved] = useState(false);
  const [selected, setSelected] = useState('');
  const library = useCase1Resource<Scenario[]>(source === 'saved' ? endpoint : null);
  const current = library.data?.find(item => item.scenario_id === selected) ?? library.data?.[0];

  function change(next: Row[]) {
    setMissingName(false);
    setRows(next);
    setPoints(undefined);
    setSaved(false);
    setError('');
    setNote('');
  }

  function edit(i: number, patch: Partial<Row>) {
    change(rows.map((row, idx) => idx === i ? { ...row, ...patch } : row));
  }

  function insert(index: number) {
    const near = rows[index] ?? rows[index - 1];
    if (!near || rows.length >= 100) return;
    change([...rows.slice(0, index), { ...near, term: '' }, ...rows.slice(index)]);
    requestAnimationFrame(() => grid.current?.querySelectorAll<HTMLInputElement>('[data-term]')[index]?.focus());
  }

  function replace(next: Row[], day: string, title: string) {
    change(next);
    grid.current?.scrollTo(0, 0);
    setDate(day);
    setName(title);
    setNote('Сетка загружена в редактор. Измените параметры или рассчитайте кривую.');
  }

  async function run(action: 'load' | 'preview' | 'save') {
    setBusy(action);
    setError('');
    setNote('');
    try {
      const signal = AbortSignal.timeout(16000);
      if (action === 'load' && current) {
        const data = await requestCase1<SavedScenario>(endpoint + '/' + current.scenario_id, signal);
        if (data.version !== current.version) {
          library.retry();
          throw Error('Сценарий изменился. Проверьте обновлённый список.');
        }
        replace(data.buckets.map(fromBucket), data.curve_date, (data.name.slice(0, 111) + ' · копия'));
      } else if (action === 'preview') {
        setPoints(undefined);
        const result = await requestCase1<{ points: Point[] }>(endpoint + '/calculate', signal, { buckets: toBuckets(rows) });
        setPoints(result.points);
        setNote('Кривая рассчитана. Коэффициенты указаны для конца каждого интервала.');
      } else if (action === 'save' && points && name.trim()) {
        const result = await requestCase1<SavedScenario>(endpoint, signal,
          { buckets: toBuckets(rows), name: name.trim(), curve_date: date || undefined });
        setNote('Сценарий «' + result.name + '» сохранён в IRRBB Monitor на ' + formatDate(result.curve_date)
          + '. Мы выбрали его в поле «Дополнительный сценарий» ниже. Запустите расчёт портфеля.');
        setSaved(true);
        onSaved(result);
        setSelected(result.scenario_id);
        library.retry();
      }
    } catch (e) {
      if (action === 'save' && (e instanceof TypeError || e instanceof DOMException)) {
        setError('Не удалось подтвердить сохранение. Проверьте список в IRRBB Monitor перед повторной отправкой.');
      } else {
        setError(e instanceof DOMException ? 'Сервис не ответил вовремя. Повторите запрос позже.' : case1Error(e));
      }
    } finally { setBusy(''); }
  }

  return <fieldset className={styles.editor} disabled={!!busy}>
    <div className={styles.sources}>
      <div className={styles.tabs} role="group" aria-label="Источник кривой">
        {Object.entries({ manual: 'Вручную', market: 'Из MOEX', saved: 'Из IRRBB Monitor' }).map(([id, title]) =>
          <button key={id} aria-pressed={source === id} onClick={() => setSource(id)}>{title}</button>)}
      </div>
      {source === 'manual' && <span>Начало сетки — 0. Сдвиг на 100 б.п. прибавляет 1 п.п. к ставке.</span>}
      {source === 'market' && <MarketSource initialDate={initialDate} copy={(snapshot, scenario) =>
        replace(fromMarket(snapshot, scenario), snapshot.date, '')} />}
      {source === 'saved' && <div className={styles.source}>
        {current && <><label>Сохранённый сценарий<SelectField value={current.scenario_id} onValueChange={setSelected}>
          {library.data?.map(item => <option key={item.scenario_id} value={item.scenario_id}>
            {item.name} · {formatDate(item.curve_date)} · v{item.version}
          </option>)}
        </SelectField></label>
        <button className={s.actionLink} onClick={() => void run('load')}>Загрузить копию</button></>}
        {library.error && <span role="alert">{library.error}</span>}
        {!library.data && !library.error && <span role="status">Загружаем сценарии…</span>}
        {library.data?.length === 0 && <span>Сохранённых сценариев пока нет.</span>}
        <button className={s.actionLink} onClick={library.retry} aria-label="Обновить список сценариев"><RefreshCw size={15} /></button>
      </div>}
    </div>
    <div ref={grid} className={styles.grid} role="region" aria-label="Интервалы кривой" tabIndex={0}>
      <div className={styles.titles} aria-hidden="true">
        <span>Срок до</span><span>Ставка, %</span><span>Сдвиг, б.п.</span><span>Со сдвигом</span><span>Дисконт-фактор</span>
      </div>
      {rows.map((row, i) => {
        const point = points?.[i];
        const suffix = ', интервал ' + (i + 1);
        return <div key={i} className={styles.row}>
          <div className={styles.term}>
            <label><span>Срок до</span><input data-term="" aria-label={'Срок до' + suffix} inputMode="decimal" value={row.term}
              onChange={e => edit(i, { term: e.target.value })} /></label>
            <SelectField aria-label={'Единица срока' + suffix} value={row.unit} onValueChange={u => edit(i, { unit: u as Unit })}>
              {Object.entries(unitNames).map(([id, title]) => <option key={id} value={id}>{title}</option>)}
            </SelectField>
          </div>
          <label><span>Ставка, %</span><input aria-label={'Ставка, %' + suffix} inputMode="decimal"
            value={row.rate} onChange={e => edit(i, { rate: e.target.value })} /></label>
          <label><span>Сдвиг, б.п.</span><input aria-label={'Сдвиг, б.п.' + suffix} inputMode="text"
            value={row.shock} onChange={e => edit(i, { shock: e.target.value })} /></label>
          <div><span>Со сдвигом</span>{point ? rate.format(Number(point.stressed_rate_pct)) + ' %' : '—'}</div>
          <div><span>Дисконт-фактор</span>{point ? factor.format(Number(point.discount_factor)) : '—'}</div>
          <div className={styles.controls}>
            <button disabled={rows.length >= 100} title="Вставить интервал перед этим сроком"
              aria-label={'Вставить интервал перед строкой ' + (i + 1)} onClick={() => insert(i)}><Plus size={15} /></button>
            <button disabled={rows.length === 1} aria-label={'Удалить интервал ' + (i + 1)}
              onClick={() => change(rows.filter((_, n) => n !== i))}><Trash2 size={15} /></button>
          </div>
        </div>;
      })}
    </div>
    <div className={p.actions}>
      <button className={s.actionLink} disabled={rows.length >= 100} onClick={() => insert(rows.length)}><Plus size={15} />Добавить интервал</button>
      <button className={p.submit} onClick={() => void run('preview')}>Рассчитать кривую</button>
      <span className={styles.hint}>Последний интервал должен покрывать срок всех платежей.</span>
    </div>
    {points && <form className={styles.save} onSubmit={event => {
      event.preventDefault();
      if (busy || saved) return;
      if (!name.trim()) {
        setMissingName(true);
        nameInput.current?.focus();
        return;
      }
      void run('save');
    }}>
      <div className={styles.source}>
        <label>Название сценария<input ref={nameInput} value={name} maxLength={120} placeholder="Введите название"
          aria-required="true" aria-invalid={missingName} aria-describedby={missingName ? nameErrorId : undefined}
          onChange={e => { setName(e.target.value); setMissingName(false); setSaved(false); setNote(''); setError(''); }} /></label>
        <label>Дата кривой<input type="date" min="0001-01-01" max="9999-12-31" value={date}
          onChange={e => { setDate(e.target.value); setSaved(false); setNote(''); setError(''); }} /></label>
        <button type="submit" className={s.actionLink} disabled={saved}>
          {saved ? <><Check size={15} />Сохранено</> : <><Save size={15} />Сохранить в IRRBB Monitor</>}</button>
      </div>
      {missingName && <span id={nameErrorId} className={styles.error} role="alert">Введите название сценария для сохранения.</span>}
      {!saved && <span className={styles.hint}>{!date && 'Без даты используем сегодняшний день. '}
        Сценарий будет виден всем в IRRBB Monitor. После сохранения он добавится к кривым MOEX в форме ниже.</span>}
    </form>}
    {busy && <div role="status">{busy === 'save' ? 'Сохраняем…' : busy === 'load' ? 'Загружаем…' : 'Рассчитываем…'}</div>}
    {error && <div className={styles.error} role="alert">{error}</div>}
    {note && <div role="status">{note}</div>}
  </fieldset>;
}

export default function CurveEditor(props: EditorProps) {
  const [opened, setOpened] = useState(false);
  return <details className={p.panel} onToggle={e => { if (e.currentTarget.open) setOpened(true); }}>
    <summary className={styles.summary}><ChartSpline size={18} aria-hidden="true" />
      Конструктор кривых<ChevronDown size={17} aria-hidden="true" /></summary>
    {opened && <Editor {...props} />}
  </details>;
}
