import { useState } from 'react';
import type { FormEvent } from 'react';
import { requestCase1 } from './data/case1';
import { case1Error } from './data/useCase1Resource';
import s from './App.module.css';
import p from './SyntheticPortfolio.module.css';

const maxBytes = 4 * 1024 * 1024;

export default function PortfolioUpload({ portfolio, busy, onStart }: {
  portfolio?: string; busy: boolean; onStart: (id: string, portfolio: string) => void;
}) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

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
      const panel = formElement.closest('details');
      if (panel) panel.open = false;
      onStart(started.id, portfolioId);
    } catch (reason) {
      setError(case1Error(reason));
    } finally {
      setSubmitting(false);
    }
  }

  return <details className={p.panel} id="portfolio-upload">
    <summary className={p.sectionToggle}>Загрузить отчётные срезы</summary>
    <form onSubmit={(event) => { void submit(event); }}>
      <fieldset className={p.fields} disabled={busy || submitting}>
        <div className={p.fieldsRow}>
          <label>Идентификатор портфеля
            <input name="portfolio_id" defaultValue={portfolio} required maxLength={64}
              pattern="[A-Za-z0-9_\\-]+" aria-describedby="portfolio-id-format" />
            <small id="portfolio-id-format">Латинские буквы, цифры, дефис и подчёркивание</small>
          </label>
          <label>Кривые дисконтирования
            <select name="valuation">
              <option value="team2">MOEX</option>
              <option value="reference">Контрольные кривые Excel</option>
            </select>
          </label>
        </div>
        <div className={p.fieldsRow}>
          <label>Первая дата<input type="date" name="before_date" max="9969-12-31" required /></label>
          <label>CSV первого среза<input type="file" name="before_csv" accept=".csv,text/csv" required /></label>
        </div>
        <div className={p.fieldsRow}>
          <label>Вторая дата<input type="date" name="after_date" max="9969-12-31" required /></label>
          <label>CSV второго среза<input type="file" name="after_csv" accept=".csv,text/csv" required /></label>
        </div>
        <div><button className={p.submit}>Загрузить и рассчитать</button></div>
      </fieldset>
      {submitting && <p role="status">Отправляем срезы…</p>}
      {error && <p className={s.notice} role="alert">{error}</p>}
    </form>
  </details>;
}
