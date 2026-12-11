import { formatSignedRub } from '../domain/sensitivity';
import s from './DeltaBarChart.module.css';

export interface DeltaBar {
  key: string;
  label: string;
  value: number;
}

/** Signed PV changes on one common scale, in the caller's display order. */
export default function DeltaBarChart({ items, selectedKey, onSelect, label }: {
  items: DeltaBar[]; selectedKey: string | null; onSelect?: (key: string) => void; label: string;
}) {
  const extent = Math.max(1, ...items.map((item) => Math.abs(item.value)));

  return <div className={s.chart} role="group" aria-label={label}>
    {items.map((item) => {
      const position = 50 * item.value / extent;
      const content = <>
        <span className={s.label}>{item.label}</span>
        <span className={s.track} aria-hidden="true">
          <span className={s.bar} data-sign={Math.sign(item.value)}
            style={{ left: `${50 + Math.min(0, position)}%`, width: `${Math.abs(position)}%` }} />
        </span>
        <span className={s.value}>{formatSignedRub(item.value)}</span>
      </>;

      return onSelect
        ? <button key={item.key} type="button" className={s.row} aria-pressed={selectedKey === item.key}
          onClick={() => onSelect(item.key)}>{content}</button>
        : <div key={item.key} className={s.row}>{content}</div>;
    })}
  </div>;
}
