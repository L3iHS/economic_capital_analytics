import type { Data, Layout } from 'plotly.js';
import { modernPlotLabel, Plot, plotConfig, plotTheme, useViewportWidth } from './plotTheme';

export default function MonthlyPaymentsChart({ months, principal, interest, currency }: {
  months: string[]; principal: number[]; interest: number[]; currency: string;
}) {
  const theme = plotTheme();
  const narrow = useViewportWidth() < 600;
  const data: Data[] = [
    { type: 'bar', name: 'Тело долга', x: months, y: principal, marker: { color: theme.primarySeries } },
    { type: 'bar', name: 'Проценты', x: months, y: interest, marker: { color: theme.secondarySeries } },
  ];
  const hoverlabel = modernPlotLabel();
  const layout: Partial<Layout> & { barcornerradius?: number } = {
    autosize: true, paper_bgcolor: theme.background, plot_bgcolor: theme.background,
    font: { family: theme.font, color: theme.secondary, size: 12 },
    margin: { l: 8, r: 8, t: 8, b: 32 }, barmode: 'relative', hovermode: 'x unified', dragmode: false,
    ...(hoverlabel && { hoverlabel, barcornerradius: 4 }),
    showlegend: true, legend: { orientation: 'h' },
    xaxis: { type: 'category', fixedrange: true, automargin: true,
      tickvals: narrow ? months.filter((_, index) => index % 3 === 0) : months },
    yaxis: { fixedrange: true, automargin: true, title: { text: currency }, gridcolor: theme.grid,
      zerolinecolor: theme.secondary },
  };
  return <div role="img" aria-label={`Тело долга и проценты по месяцам, ${currency}`} style={{ height: '100%' }}>
    <Plot data={data} layout={layout} config={plotConfig} style={{ width: '100%', height: '100%' }} />
  </div>;
}
