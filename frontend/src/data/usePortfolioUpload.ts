import { useState } from 'react';
import type { FormEvent } from 'react';
import type { CustomSelection } from './case1';
import { requestCase1 } from './case1';
import { case1Error } from './useCase1Resource';

const maxBytes = 4 * 1024 * 1024;

export function usePortfolioUpload(onStart: (id: string, portfolio: string) => void) {
  const [choice, setChoice] = useState<CustomSelection>();
  const [dates, setDates] = useState({ before: '', after: '' });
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
        portfolio_id: portfolioId, valuation, custom_scenario: valuation === 'team2' ? choice : undefined,
        before_date: beforeDate, after_date: afterDate, before_csv, after_csv,
      });
      formElement.reset();
      setDates({ before: '', after: '' });
      setValuation('team2');
      setChoice(undefined);
      onStart(started.id, portfolioId);
    } catch (reason) {
      setError(case1Error(reason));
    } finally {
      setSubmitting(false);
    }
  }

  function changeDate(period: 'before' | 'after', value: string) {
    setDates((previous) => ({ ...previous, [period]: value }));
  }

  return { choice, setChoice, dates, changeDate, submitting, error, valuation, setValuation, submit };
}
