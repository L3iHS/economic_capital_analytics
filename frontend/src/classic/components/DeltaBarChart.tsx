import { useMemo, useState } from 'react';
import type { Data, Layout } from 'plotly.js';
import { formatSignedRub } from '../../domain/sensitivity';
import { Plot, plotConfig, plotTheme, useViewportWidth } from '../../components/plotTheme';

export interface DeltaBar {
  key: string;
  label: string;
  value: number;
}

/** Horizontal bars of signed PV changes; the largest effect is drawn on top. */
export default function DeltaBarChart({ items, selectedKey, onSelect, label }: {
  items: DeltaBar[]; selectedKey: string | null; onSelect?: (key: string) => void; label: string;
}) {
  const width = useViewportWidth();
  const [error, setError] = useState(false);
  const figure = useMemo(() => {
    const theme = plotTheme();
    const ordered = [...items].reverse();
    const narrow = width < 600;
    const data: Data[] = [{
      type: 'bar', orientation: 'h',
      y: ordered.map((item) => item.key), x: ordered.map((item) => item.value),
      text: ordered.map((item) => formatSignedRub(item.value)), textposition: 'auto', insidetextanchor: 'middle',
      insidetextfont: { color: theme.background, size: narrow ? 10 : 12 },
      outsidetextfont: { color: theme.text, size: narrow ? 10 : 12 }, cliponaxis: false,
      customdata: ordered.map((item) => [item.key, item.label, formatSignedRub(item.value)]),
      hovertemplate: '<b>%{customdata[1]}</b><br>ΔPV %{customdata[2]} ₽<extra></extra>',
      marker: {
        color: ordered.map((item) => item.value < 0 ? theme.negative : item.value > 0 ? theme.positive : theme.residual),
        line: { color: ordered.map((item) => item.key === selectedKey ? theme.text : 'rgba(0,0,0,0)'), width: 1.5 },
      },
    }];
    const extreme = Math.max(1, ...items.map((item) => Math.abs(item.value)));
    const layout: Partial<Layout> = {
      autosize: true, paper_bgcolor: theme.background, plot_bgcolor: theme.background,
      font: { family: theme.font, color: theme.secondary, size: 12 },
      margin: { l: 8, r: 8, t: 6, b: 10 }, showlegend: false, hovermode: 'closest', dragmode: false, bargap: 0.32,
      hoverlabel: { bgcolor: theme.background, bordercolor: theme.grid, font: { color: theme.text } },
      xaxis: { range: [-extreme * (narrow ? 1.9 : 1.45), extreme * (narrow ? 1.9 : 1.45)], showgrid: true,
        gridcolor: theme.grid, griddash: 'dot', zeroline: true, zerolinecolor: theme.secondary,
        showticklabels: false, fixedrange: true },
      yaxis: { type: 'category', tickvals: ordered.map((item) => item.key), ticktext: ordered.map((item) => item.label),
        tickfont: { size: narrow ? 10 : 12, color: theme.text }, automargin: true, fixedrange: true },
    };
    return { data, layout };
  }, [items, selectedKey, width]);

  if (error) return <p role="alert">График недоступен. Значения показаны в таблице.</p>;
  return <div role="img" aria-label={label} style={{ width: '100%', height: '100%' }}>
    <Plot data={figure.data} layout={figure.layout} config={plotConfig}
      style={{ width: '100%', height: '100%' }} onError={() => setError(true)}
      onClick={(event: { points?: { customdata?: unknown }[] }) => {
        const custom = event.points?.[0]?.customdata;
        if (onSelect && Array.isArray(custom) && typeof custom[0] === 'string') onSelect(custom[0]);
      }} />
  </div>;
}
