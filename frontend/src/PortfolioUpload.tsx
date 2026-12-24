import SelectField from './components/SelectField';
import { useState } from 'react';
import { FileUp } from 'lucide-react';
import { usePortfolioUpload } from './data/usePortfolioUpload';
import type { UploadCurve } from './data/usePortfolioCurve';
import CurvePreview from './components/CurvePreview';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';
import layout from './PortfolioDynamics.module.css';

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

function SnapshotInput({ tag, period, label, changeDate }: {
  changeDate: (period: 'before' | 'after', value: string) => void;
  tag: 'A' | 'B'; period: 'before' | 'after'; label: string;
}) {
  return <div className={layout.uploadSnapshot} role="group" aria-label={label}>
    <h3><span>{tag}</span>{label}</h3>
    <label>Отчётная дата<input type="date" name={`${period}_date`} onChange={(e) => changeDate(period, e.target.value)} max="9969-12-31" required /></label>
    <SnapshotFile name={`${period}_csv`} label={`CSV среза ${tag}`} />
  </div>;
}

export default function PortfolioUpload({ portfolio, busy, onStart, curve }: {
  curve: UploadCurve;
  portfolio?: string; busy: boolean; onStart: (id: string, portfolio: string) => void;
}) {
  const { dates, changeDate, submitting, error, submit } = usePortfolioUpload(onStart, curve);
  const { valuation, setValuation, choice, setChoice, savedId } = curve;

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
            <SelectField name="valuation" value={valuation} onValueChange={value => setValuation(value === 'reference' ? 'reference' : 'team2')}>
              <option value="team2">MOEX</option>
              <option value="reference">Контрольные кривые Excel</option>
            </SelectField>
          </label>
        </div>
        <div className={`${p.fieldsRow} ${layout.uploadSnapshots}`}>
          <SnapshotInput changeDate={changeDate} tag="A" period="before" label="Первый срез" />
          <SnapshotInput changeDate={changeDate} tag="B" period="after" label="Второй срез" />
        </div>
        {valuation === 'team2' && <CurvePreview {...dates} savedId={savedId} choice={choice} onChoice={setChoice} />}
        <div><button className={p.submit}>Загрузить и рассчитать</button></div>
      </fieldset>
      {submitting && <p role="status">Отправляем срезы…</p>}
      {error && <p className={s.notice} role="alert">{error}</p>}
    </form>
  </section>;
}
