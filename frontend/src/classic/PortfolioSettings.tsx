import SelectField from './components/SelectField';
import { useEffect, useState } from 'react';
import { creditPortfolio, dealTypes, requestCase1 } from '../data/case1';
import type { Composition, PortfolioOptions } from '../data/case1';
import p from './SyntheticPortfolio.module.css';

const typeName = (type: string) => type === 'DEPOSIT' ? 'Депозиты' : type;

export function CompositionLine({ counts }: { counts: Composition }) {
  return <p className={p.subtle}>
    {dealTypes.filter((type) => counts[type] > 0).map((type) => `${typeName(type)} — ${counts[type]}`).join(' · ')}
  </p>;
}

function Range({ label, values, min, max, step = 1, scale = 1, onChange }: {
  label: string; values: [number, number]; min: number; max: number; step?: number;
  scale?: number; onChange: (values: [number, number]) => void;
}) {
  return <div className={p.fieldsRow} role="group" aria-label={label}>
    <label>{label}, от<input type="number" min={min} max={max} step={step}
      value={values[0] / scale} required onChange={(event) =>
        onChange([Math.round(Number(event.target.value) * scale), values[1]])} /></label>
    <label>{label}, до<input type="number" min={min} max={max} step={step}
      value={values[1] / scale} required onChange={(event) =>
        onChange([values[0], Math.round(Number(event.target.value) * scale)])} /></label>
  </div>;
}

export default function PortfolioSettings({ count, options, onChange }: {
  count: number; options: PortfolioOptions; onChange: (value: PortfolioOptions) => void;
}) {
  const [mixed, setMixed] = useState(options.shares[3] > 0);
  const key = options.shares.join(',');
  const [preview, setPreview] = useState<{ key: string; counts: Composition }>();

  useEffect(() => {
    const controller = new AbortController();
    const shares = key.split(',').map(Number);
    if (count < 1 || count > 10000 || !Number.isInteger(count)
      || shares.some((share) => share < 0) || shares.reduce((sum, share) => sum + share, 0) !== 100) return;
    const timer = window.setTimeout(() => {
      requestCase1<Composition>('/api/case1/composition', controller.signal, { count, portfolio: { shares } })
        .then((counts) => { if (!controller.signal.aborted) setPreview({ key: `${count}:${key}`, counts }); })
        .catch(() => { if (!controller.signal.aborted) setPreview(undefined); });
    }, 150);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [count, key]);

  return <>
    <div className={p.fieldsRow}>
      <label>Состав<SelectField value={mixed ? 'mixed' : 'credit'} onValueChange={(value) => {
        const nextMixed = value === 'mixed';
        setMixed(nextMixed);
        onChange({ ...options, shares: nextMixed ? [25, 25, 25, 25] : creditPortfolio.shares });
      }}>
        <option value="credit">Только кредиты</option><option value="mixed">Кредиты и депозиты</option>
      </SelectField></label>
      <label>Периодичность<SelectField value={options.periods.join(',')} onValueChange={(value) =>
        onChange({ ...options, periods: value === '1' ? [1] : value === '3' ? [3] : [1, 3] })}>
        <option value="1,3">Месяц или квартал</option><option value="1">Ежемесячно</option><option value="3">Ежеквартально</option>
      </SelectField></label>
    </div>
    <Range label="Срок, мес." values={options.term_months} min={1} max={360}
      onChange={(term_months) => onChange({ ...options, term_months })} />
    {preview?.key === `${count}:${key}` && <CompositionLine counts={preview.counts} />}
    <details>
      <summary>Доли, суммы и ставки по сделкам</summary>
      <div className={p.fieldsRow}>
        {dealTypes.slice(0, mixed ? 4 : 3).map((type, index) => <label key={type}>{typeName(type)}, %
          <input type="number" min={0} max={100} value={options.shares[index]} required
            onChange={(event) => {
              const shares: PortfolioOptions['shares'] = [...options.shares];
              shares[index] = Number(event.target.value);
              onChange({ ...options, shares });
            }} />
        </label>)}
      </div>
      <Range label="Сумма, ₽" values={options.principal} min={1} max={1_000_000_000}
        onChange={(principal) => onChange({ ...options, principal })} />
      <Range label="Ставка сделки, %" values={options.rate_bps} min={0} max={100} step={0.01} scale={100}
        onChange={(rate_bps) => onChange({ ...options, rate_bps })} />
    </details>
  </>;
}
