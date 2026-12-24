import { useLayoutEffect, useRef, useState } from 'react';
import type { CSSProperties, KeyboardEvent } from 'react';
import type { DnpvChange } from '../data/case1';
import { signedRub } from '../domain/portfolio';
import { chartScale } from './chartScale';
import s from './PortfolioStressChart.module.css';

export interface StressRow extends DnpvChange {
  id: string;
  label: string;
}

const axisNumber = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const shortLabels: Record<string, string> = {
  'Параллельно вверх': 'Сдвиг ↑', 'Параллельно вниз': 'Сдвиг ↓',
  'Короткие ставки вверх': 'Кратк. ↑', 'Короткие ставки вниз': 'Кратк. ↓',
  'Рост крутизны': 'Наклон ↑', 'Снижение крутизны': 'Наклон ↓',
};

function moveFocus(event: KeyboardEvent<HTMLDivElement>) {
  const buttons = Array.from(event.currentTarget.querySelectorAll('button'));
  const index = buttons.indexOf(event.target as HTMLButtonElement);
  if (index < 0) return;
  const next = { ArrowLeft: Math.max(0, index - 1), ArrowRight: Math.min(buttons.length - 1, index + 1),
    Home: 0, End: buttons.length - 1 }[event.key];
  if (next === undefined) return;
  event.preventDefault();
  buttons[next]?.focus();
}

export default function PortfolioStressChart({ rows, before, after, selected, onSelect }: {
  rows: StressRow[]; before: string; after: string; selected: string; onSelect: (id: string) => void;
}) {
  const chart = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [hovered, setHovered] = useState<string>();
  const [focused, setFocused] = useState<string>();
  useLayoutEffect(() => {
    const node = chart.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const previewId = hovered ?? focused;
  const active = rows.find((row) => row.id === previewId) ?? rows.find((row) => row.id === selected);
  const values = rows.map(({ before, after }) => [Number(before), Number(after)] as const);
  const scale = chartScale(values.flat());
  const extent = Math.max(-scale.low, scale.high);
  const unit = extent >= 1e9 ? 1e9 : extent >= 1e6 ? 1e6 : extent >= 1e3 ? 1e3 : 1;
  const unitLabel = { 1: '₽', 1000: 'тыс. ₽', 1000000: 'млн ₽', 1000000000: 'млрд ₽' }[unit];
  const left = width < 420 ? 38 : 48;
  const right = 4;
  const height = width < 440 ? 158 : 184;
  const band = Math.max(0, width - left - right) / Math.max(1, rows.length);
  const bar = Math.min(24, band * .25);
  const y = (value: number) => 20 + (height - 27) * (scale.high - value) / (scale.high - scale.low);
  const zero = y(0);
  const compact = width < 620;
  function accessibleLabel(row: StressRow) {
    const short = compact && shortLabels[row.label];
    const label = short ? short + ' · ' + row.label : row.label;
    return `${label}. ${before}: ${signedRub(row.before)}. ${after}: ${signedRub(row.after)}. Изменение: ${signedRub(row.delta)}`;
  }

  return <section className={s.chart} aria-labelledby="stress-chart" onPointerDown={() => setFocused(undefined)}>
    <div className={s.header}>
      <h2 id="stress-chart">dNPV по стресс-сценариям</h2>
      <div className={s.legend}>
        <span><i data-series="a">A</i>{before}</span><span><i data-series="b">B</i>{after}</span>
      </div>
    </div>
    <div className={s.canvas} ref={chart} style={{ '--axis-inset': `${left}px`, '--scenario-count': rows.length } as CSSProperties}>
      {width > 80 && <svg width={width} height={height} aria-hidden="true">
        <text x={0} y={10} className={s.tick}>{unitLabel}</text>
        {scale.ticks.map((tick) => <g key={tick}>
          <line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} className={tick === 0 ? s.zero : s.grid} />
          <text x={left - 7} y={y(tick) + 4} textAnchor="end" className={s.tick}>{axisNumber.format(tick / unit)}</text>
        </g>)}
        {values.map(([a, b], index) => {
          const row = rows[index]!;
          const center = left + band * (index + .5);
          return <g key={row.id} className={s.group} data-inspected={previewId === row.id}
            data-selected={selected === row.id} style={{ '--bar-delay': `${index * 24}ms`, '--zero': `${zero}px` } as CSSProperties}
            onPointerEnter={(event) => { if (event.pointerType !== 'touch') setHovered(row.id); }}
            onPointerLeave={() => setHovered(undefined)} onClick={() => onSelect(row.id)}>
            <rect className={s.bandHighlight} x={left + band * index + 2} y={16}
              width={Math.max(0, band - 4)} height={height - 20} rx={7} />
            {[a, b].map((value, series) => <rect key={series} className={s.bar} data-series={series ? 'b' : 'a'}
              x={center + (series ? 1.5 : -bar - 1.5)} y={Math.min(y(value), zero)}
              width={bar} height={Math.max(1, Math.abs(y(value) - zero))} rx={2} />)}
          </g>;
        })}
      </svg>}
      <div className={s.scenarios} role="group" aria-label="Стресс-сценарии на графике" onKeyDown={moveFocus}>
        {rows.map((row) => <button key={row.id} type="button" aria-pressed={row.id === selected}
          data-inspected={previewId === row.id}
          aria-label={accessibleLabel(row)}
          onPointerEnter={(event) => { if (event.pointerType !== 'touch') setHovered(row.id); }}
          onPointerLeave={() => setHovered(undefined)}
          onFocus={(event) => {
            if (event.currentTarget.matches(':focus-visible')) {
              setHovered(undefined);
              setFocused(row.id);
            }
          }}
          onBlur={() => setFocused(undefined)} onClick={() => onSelect(row.id)}>
          {row.id.startsWith('custom-') && (compact || row.label.length > 28)
            ? 'Свой' : compact ? shortLabels[row.label] ?? row.label : row.label}
        </button>)}
      </div>
    </div>
    <div className={s.readout}>
      <div className={s.context}><span>{active && active.id !== selected ? 'Просмотр' : 'Выбранный сценарий'}</span>
        <strong>{active?.label ?? '—'}</strong></div>
      <div className={s.figures}>
        <span><i data-series="a">A</i>{active ? signedRub(active.before) : '—'}</span>
        <span><i data-series="b">B</i>{active ? signedRub(active.after) : '—'}</span>
        <span><i>Δ</i>{active ? signedRub(active.delta) : '—'}</span>
      </div>
    </div>
  </section>;
}
