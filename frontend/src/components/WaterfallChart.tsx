import { useLayoutEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import { factorLabel } from '../data/dnpvAnalysis';
import type { AnalysisResult } from '../data/dnpvAnalysis';
import { formatSignedRub } from '../domain/sensitivity';
import { chartScale } from './chartScale';
import s from './WaterfallChart.module.css';

const axisNumber = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const compactNumber = new Intl.NumberFormat('ru-RU', { notation: 'compact', maximumFractionDigits: 1, signDisplay: 'exceptZero' });
const shortNames: Record<string, string> = {
  time: 'Время', settled_payments: 'Прошлые платежи', curves: 'Кривые',
  cashflows: 'График', entries: 'Новые сделки', exits: 'Выбывшие сделки',
  contract_rate: 'Ставка', residual: 'Остаток', accrued_interest: 'Проценты',
  remaining_days: 'Срок', payment_period: 'Периоды', market_rate: 'Рынок', stress_shift: 'Стресс',
};

function labelLines(label: string, space: number) {
  const maxLength = Math.max(6, Math.floor((space - 10) / 6.4));
  if (label.length <= maxLength) return [label];
  const cut = label.lastIndexOf(' ', maxLength);
  if (cut <= 0) return [label.slice(0, maxLength - 1) + '…'];
  const tail = label.slice(cut + 1);
  return [label.slice(0, cut), tail.length > maxLength ? tail.slice(0, maxLength - 1) + '…' : tail];
}

export default function WaterfallChart({ result, selectedKey, onSelect }: {
  result: AnalysisResult['selected']; selectedKey: string | null; onSelect: (key: string) => void;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [hovered, setHovered] = useState<string>();
  useLayoutEffect(() => {
    const node = frame.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const delta = Number(result.delta);
  const changes = Object.entries(result.contributions)
    .filter(([, value]) => Number(value) !== 0)
    .map(([id, value]) => ({ id, key: 'factor:' + id, name: factorLabel(id), value: Number(value) }));
  if (Number(result.residual)) {
    changes.push({ id: 'residual', key: 'residual', name: 'Остаток модели', value: Number(result.residual) });
  }
  if (Number(result.rounding)) {
    changes.push({ id: 'rounding', key: 'rounding', name: 'Округление', value: Number(result.rounding) });
  }
  let balance = 0;
  const steps = [{ id: 'start', key: 'start', name: 'Начало', value: 0, start: 0, end: 0 }];
  for (const change of changes) {
    const start = balance;
    balance += change.value;
    steps.push({ ...change, start, end: balance });
  }
  steps.push({ id: 'total', key: 'total', name: 'Итого', value: delta, start: 0, end: delta });

  const scale = chartScale(steps.flatMap(({ start, end }) => [start, end]), 4);
  const extent = Math.max(-scale.low, scale.high);
  const unit = extent >= 1e9 ? 1e9 : extent >= 1e6 ? 1e6 : extent >= 1e3 ? 1e3 : 1;
  const currency = '₽';
  const unitLabel = unit === 1e9 ? `млрд ${currency}` : unit === 1e6 ? `млн ${currency}`
    : unit === 1e3 ? `тыс. ${currency}` : currency;
  const { width, height } = size;
  const left = width < 460 ? 34 : 50;
  const top = 24;
  const right = Math.max(left, width - 8);
  const bottom = Math.max(top, height - 42);
  const band = (right - left) / steps.length;
  const barWidth = Math.min(54, band * .61);
  const y = (value: number) => top + (bottom - top) * (scale.high - value) / (scale.high - scale.low);
  const hoverIndex = steps.findIndex((step) => step.key === hovered);
  const hoverStep = steps[hoverIndex];
  const hoverY = hoverStep ? Math.min(y(hoverStep.start), y(hoverStep.end)) : 0;

  return <div ref={frame} className={s.chart}
    role="img" aria-label="Разложение изменения dNPV. Для выбора фактора клавиатурой используйте таблицу.">
    {width > 75 && height > 75 && <svg width={width} height={height} aria-hidden="true">
      <text x={0} y={11} className={s.axisLabel}>{unitLabel}</text>
      {scale.ticks.map((tick) => <g key={tick}>
        <line x1={left} x2={right} y1={y(tick)} y2={y(tick)} className={tick === 0 ? s.zero : s.grid} />
        <text x={left - 7} y={y(tick) + 4} textAnchor="end" className={s.axisLabel}>{axisNumber.format(tick / unit)}</text>
      </g>)}
      {steps.map(({ id, key, name, start, end, value }, index) => {
        const x = left + band * (index + .5);
        const barTop = Math.min(y(start), y(end));
        const barBottom = Math.max(y(start), y(end));
        const lines = labelLines(band < 82 ? shortNames[id] ?? name : name, band);
        const factor = key.startsWith('factor:');
        return <g key={key} className={s.step} data-factor={factor} data-selected={factor && selectedKey === id}
          data-hovered={hovered === key} onPointerEnter={(event) => {
            if (event.pointerType !== 'touch') setHovered(key);
          }} onPointerLeave={() => setHovered(undefined)} onClick={factor ? () => onSelect(id) : undefined}>
          <rect className={s.highlight} x={x - band / 2 + 2} y={top - 4} rx={7}
            width={Math.max(0, band - 4)} height={bottom - top + 8} />
          {index < steps.length - 1 && <line className={s.connector} x1={x + barWidth / 2}
            x2={x + band - barWidth / 2} y1={y(end)} y2={y(end)} />}
          {value !== 0 && <rect className={s.bar} data-tone={id === 'total' ? 'total' : !factor ? 'residual' : value < 0 ? 'negative' : 'positive'}
            x={x - barWidth / 2} y={barTop} width={barWidth} height={Math.max(2, barBottom - barTop)} rx={4} />}
          {band > 45 && <text className={s.value} x={x}
            y={value < 0 && barBottom < bottom - 17 ? barBottom + 15 : barTop - 7} textAnchor="middle">
            {band >= 114 || Math.abs(value) < 1000 ? formatSignedRub(value) : compactNumber.format(value)}
          </text>}
          <text className={s.category} x={x} y={bottom + 17} textAnchor="middle">
            {lines.map((line, j) => <tspan key={j} x={x} dy={j ? 12 : 0}>{line}</tspan>)}
          </text>
        </g>;
      })}
    </svg>}
    {hoverStep && <div className={s.tooltip} aria-hidden="true" data-below={hoverY < 62} style={{
      '--point-x': `${left + band * (hoverIndex + .5)}px`,
      '--point-y': `${hoverY < 62 ? hoverY + 12 : hoverY - 9}px`,
    } as CSSProperties}>
      <strong>{hoverStep.name}</strong>
      <span>{formatSignedRub(hoverStep.value)} {currency}</span>
    </div>}
    <span className={s.srOnly}>Изменение {formatSignedRub(delta)} {currency}</span>
  </div>;
}
