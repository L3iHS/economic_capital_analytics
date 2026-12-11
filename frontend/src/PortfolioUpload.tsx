import SelectField from './components/SelectField';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { FileUp } from 'lucide-react';
import { requestCase1 } from './data/case1';
import { case1Error } from './data/useCase1Resource';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

const maxBytes = 4 * 1024 * 1024;

function SnapshotFile({ name, label }: { name: string; label: string }) {
  const [filename, setFilename] = useState('');
  return <label>
    {label}
    <span className={p.filePicker}>
      <input type="file" name={name} accept=".csv,text/csv" aria-label={label} required
        onChange={(event) => setFilename(event.target.files?.[0]?.name ?? '')} />
      <FileUp size={15} aria-hidden="true" />
      <span title={filename || undefined} aria-hidden="true">{filename || 'Выбрать CSV'}</span>
    </span>
  </label>;
}

function SnapshotInput({ tag, period, label }: {
  tag: 'A' | 'B'; period: 'before' | 'after'; label: string;
}) {
  return <div className={layout.uploadSnapshot} role="group" aria-label={label}>
    <h3><span>{tag}</span>{label}</h3>
    <label>Отчётная дата<input type="date" name={`${period}_date`} max="9969-12-31" required /></label>
    <SnapshotFile name={`${period}_csv`} label={`CSV среза ${tag}`} />
  </div>;
}

export default function PortfolioUpload({ portfolio, busy, onStart }: {
  portfolio?: string; busy: boolean; onStart: (id: string, portfolio: string) => void;
}) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [valuation, setValuation] = useState('team2');

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const before = form.get('before_csv') as File;
    const after = form.get('after_csv') as File;
    const portfolioId = String(form.get('portfolio_id'));
    const beforeDate = String(form.get('before_date'));
    const afterDate = String(form.get('after_date'));
    if (beforeDate >= afterDate) {
      setError('Вторая дата должна быть позже первой.');
      return;
    }
    if (before.size > maxBytes || after.size > maxBytes) {
      setError('Размер каждого CSV должен быть не больше 4 МБ.');
      return;
    }
    setSubmitting(true);
    try {
      const [before_csv, after_csv] = await Promise.all([before.text(), after.text()]);
      const started = await requestCase1<{ id: string }>('/api/case1/runs/portfolios', AbortSignal.timeout(30_000), {
        portfolio_id: portfolioId, valuation: form.get('valuation'),
        before_date: beforeDate, after_date: afterDate, before_csv, after_csv,
      });
      formElement.reset();
      setValuation('team2');
      onStart(started.id, portfolioId);
    } catch (reason) {
      setError(case1Error(reason));
    } finally {
      setSubmitting(false);
    }
  }

  return <section className={p.panel} aria-labelledby="portfolio-upload">
    <h2 className={s.sectionTitle} id="portfolio-upload">Загрузить отчётные срезы</h2>
    <form onSubmit={(event) => { void submit(event); }}>
      <fieldset className={p.fields} disabled={busy || submitting}>
        <div className={p.fieldsRow}>
          <label>Идентификатор портфеля
            <input name="portfolio_id" defaultValue={portfolio} required maxLength={64}
              pattern="[A-Za-z0-9_\\-]+" aria-describedby="portfolio-id-format" />
            <small id="portfolio-id-format">Латинские буквы, цифры, дефис и подчёркивание</small>
          </label>
          <label>Кривые дисконтирования
            <SelectField name="valuation" value={valuation} onValueChange={setValuation}>
              <option value="team2">MOEX</option>
              <option value="reference">Контрольные кривые Excel</option>
            </SelectField>
          </label>
        </div>
        <div className={`${p.fieldsRow} ${layout.uploadSnapshots}`}>
          <SnapshotInput tag="A" period="before" label="Первый срез" />
          <SnapshotInput tag="B" period="after" label="Второй срез" />
        </div>
        <div><button className={p.submit}>Загрузить и рассчитать</button></div>
      </fieldset>
      {submitting && <p role="status">Отправляем срезы…</p>}
      {error && <p className={s.notice} role="alert">{error}</p>}
    </form>
  </section>;
}
