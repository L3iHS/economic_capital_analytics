import { useState } from 'react';
import type { Layout } from 'plotly.js';
import { Plot, plotConfig, plotTheme, useViewportWidth } from './plotTheme';
import { currencyAmount } from '../domain/portfolio';
import { formatDate } from '../domain/sensitivity';

export interface Point {
  date: string;
  value: string | null;
  selected: boolean;
}

export default function PortfolioHistoryChart({ points, metric, currency }: {
  points: Point[]; metric: string; currency: string;
}) {
  const [error, setError] = useState(false);
  const width = useViewportWidth();
  if (error) return <p role="alert">График недоступен. Оценки показаны в таблице.</p>;
  const theme = plotTheme();
  const count = Math.min(width < 560 ? 3 : 6, points.length);
  const ticks = Array.from({ length: count }, (_, index) =>
    points[Math.round(index * (points.length - 1) / Math.max(1, count - 1))]!.date);
  const layout: Partial<Layout> = {
    autosize: true, paper_bgcolor: theme.background, plot_bgcolor: theme.background,
    separators: ', ',
    font: { family: theme.font, color: theme.secondary, size: 12 },
    margin: { l: 45, r: 16, t: 15, b: 42 }, hovermode: 'closest', dragmode: false,
    xaxis: { type: 'date', tickmode: 'array', tickvals: ticks, ticktext: ticks.map(formatDate),
      automargin: true, fixedrange: true, showgrid: false },
    yaxis: { automargin: true, fixedrange: true, gridcolor: theme.grid, tickformat: ',~f',
      title: { text: currency === 'RUB' ? '₽' : currency } },
    showlegend: false,
  };

  return <div role="img" aria-label={`${metric} по отчётным датам`} style={{ height: '100%' }}>
    <Plot
      data={[{
        type: 'scatter', mode: 'lines+markers', name: metric, connectgaps: false,
        x: points.map(({ date }) => date),
        y: points.map(({ value }) => value === null ? null : Number(value)),
        text: points.map(({ date, value }) => value === null ? '' : `${formatDate(date)} · ${currencyAmount(value, currency)}`),
        hovertemplate: '%{text}<extra></extra>',
        line: { color: theme.positive, width: 2 },
        marker: { color: points.map(({ selected }) => selected ? theme.total : theme.positive),
          size: points.map(({ selected }) => selected ? 10 : 6) },
      }]}
      layout={layout} config={plotConfig} style={{ width: '100%', height: '100%' }} useResizeHandler
      onError={() => setError(true)}
    />
  </div>;
}
