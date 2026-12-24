import SelectField from './components/SelectField';
import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { creditPortfolio, generatorRunKey, requestCase1, runPath } from './data/case1';
import type { CustomSelection, Parameters, PortfolioOptions, Run } from './data/case1';
import { case1Error } from './data/useCase1Resource';
import PortfolioSettings from './PortfolioSettings';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import CurveEditor from './components/CurveEditor';
import CurvePreview from './components/CurvePreview';

const standard = { s, p, PortfolioSettings, SelectField };
const defaults = { count: '12', before_date: '2022-08-31', after_date: '2022-09-30', seed: '42', percent: '10' };

export default function SyntheticPortfolio({ onOpenRun, appearance = standard }: {
  onOpenRun: (id: string) => void; appearance?: typeof standard;
}) {
  const { s, p, PortfolioSettings, SelectField } = appearance;
  const [savedId, setSavedId] = useState<string>();
  const [choice, setChoice] = useState<CustomSelection>();
  const [form, setForm] = useState(defaults);
  const [portfolio, setPortfolio] = useState<PortfolioOptions>(creditPortfolio);
  const [settingsKey, setSettingsKey] = useState(0);
  const [valuation, setValuation] = useState<'team2' | 'flat'>('team2');
  const [id, setId] = useState(() => sessionStorage.getItem(generatorRunKey));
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
            setChoice(next.parameters.custom_scenario);
            setValuation(valuation ?? 'flat');
            setPortfolio(portfolio ?? { ...creditPortfolio, shares: [25, 25, 25, 25] });
            setSettingsKey((key) => key + 1);
          }
        }
        if (next.status === 'running') timer = window.setTimeout(() => { void poll(runId); }, 800);
      } catch (error) {
        if (!controller.signal.aborted) setPollError(case1Error(error));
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
      portfolio, valuation, custom_scenario: valuation === 'team2' ? choice : undefined,
    };
    try {
      const started = await requestCase1<{ id: string }>('/api/case1/runs', AbortSignal.timeout(15_000), parameters);
      sessionStorage.setItem(generatorRunKey, started.id);
      setRun(undefined);
      setPollError('');
      setId(started.id);
    } catch (error) {
      setSubmitError(case1Error(error));
    } finally {
      setSubmitting(false);
    }
  }

  const busy = submitting || Boolean(id && !pollError && (!run || run.status === 'running'));

  return <div className={p.layout}>
    <h1 className={s.title}>Генератор портфеля</h1>
    <CurveEditor onSaved={setSavedId} initialDate={form.after_date} />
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
          <label>Кривые дисконтирования<SelectField value={valuation} onValueChange={(value) =>
            setValuation(value === 'flat' ? 'flat' : 'team2')}>
            <option value="team2">MOEX · базовая и 6 стрессов</option><option value="flat">Плоская ставка</option>
          </SelectField></label>
          {valuation === 'flat' && <label>Ставка дисконтирования, %
            <input type="number" step="any" min="-99.999999" required value={form.percent}
              onChange={(event) => change('percent', event.target.value)} /></label>}
        </div>
        {valuation === 'team2' && <CurvePreview savedId={savedId} choice={choice} onChoice={setChoice} before={form.before_date} after={form.after_date} />}
        <details><summary>Воспроизводимость</summary>
          <div className={p.fieldsRow}><label>Начальное число (seed)<input type="number" step="1" min="-9007199254740991"
            max="9007199254740991" required value={form.seed} onChange={(event) => change('seed', event.target.value)} />
          </label></div>
        </details>
        <div><button className={p.submit} type="submit">Сгенерировать и рассчитать</button></div>
      </fieldset>
      {submitError && <p role="alert">{submitError}</p>}
    </form>
    {run?.status === 'running' && <div className={p.panel}>
      <label className={p.progress} role="status">
        <span>{run.phase === 'loading_curves' ? 'Загружаем кривые дисконтирования…'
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
    {run?.status === 'completed' && <section className={p.panel}>
      <div className={p.actions}>
        <span role="status">Расчёт готов</span>
        <button className={p.submit} onClick={() => onOpenRun(run.id)}>Открыть динамику портфеля</button>
      </div>
    </section>}
  </div>;
}
