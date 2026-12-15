import { tenorLabel } from '../domain/tenor';
import { useMemo, useState } from 'react';
import type { Data, Layout } from 'plotly.js';
import type { DiscountCurve } from '../domain/sensitivity';
import { modernPlotLabel, Plot, plotConfig, plotTheme, useViewportWidth } from './plotTheme';

/** Annual rates implied by each set of discount factors, by bucket tenor. */
export default function CurveChart({ curves, selectedId, dealRate }: {
  curves: DiscountCurve[]; selectedId: string; dealRate: number;
}) {
  const width = useViewportWidth();
  const [error, setError] = useState(false);
  const figure = useMemo(() => {
    const theme = plotTheme();
    const styles: Record<string, { color: string; dash: 'solid' | 'dash' | 'dot' }> = {
      base: { color: theme.total, dash: 'solid' },
      stress: { color: theme.negative, dash: 'solid' },
      'base-plus-100': { color: theme.residual, dash: 'dash' },
      'base-minus-100': { color: theme.positive, dash: 'dash' },
      'flat-key-rate': { color: theme.secondary, dash: 'dot' },
      'moex-base': { color: theme.total, dash: 'solid' },
      'moex-parallel-up': { color: theme.negative, dash: 'solid' },
      'moex-parallel-down': { color: theme.positive, dash: 'solid' },
      'moex-short-up': { color: theme.negative, dash: 'dash' },
      'moex-short-down': { color: theme.positive, dash: 'dash' },
      'moex-steepener': { color: theme.secondary, dash: 'dot' },
      'moex-flattener': { color: theme.residual, dash: 'solid' },
    };
    // Curves that differ only in the discounting method have the same points; draw them once.
    const seen = new Set<string>();
    const distinct = curves.filter((curve) => {
      const key = curve.points.map((point) => point.factor).join(',');
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    const maxTenor = Math.max(...curves.flatMap((curve) => curve.points.map((point) => point.tenor)));
    const selectedPoints = curves.find((curve) => curve.id === selectedId)?.points.map((point) => point.factor).join(',');
    const data: Data[] = [...distinct.map((curve): Data => {
      const style = styles[curve.id] ?? { color: theme.secondary, dash: 'solid' as const };
      const selected = curve.points.map((point) => point.factor).join(',') === selectedPoints;
      return {
        type: 'scatter', mode: 'lines+markers', name: curve.name,
        x: curve.points.map((point) => point.tenor), y: curve.points.map((point) => point.zero_rate * 100),
        customdata: curve.points.map((point) => [tenorLabel(point.bucket), point.factor.toFixed(4)]),
        hovertemplate: `<b>${curve.name}</b><br>%{customdata[0]}: %{y:.2f}%<br>DF %{customdata[1]}<extra></extra>`,
        line: { color: style.color, dash: style.dash, width: selected ? 3 : 1.4 },
        marker: { size: selected ? 6 : 3, color: style.color },
        opacity: selected ? 1 : 0.55,
      };
    }), {
      type: 'scatter', mode: 'lines', name: 'Ставка сделки',
      x: [0, maxTenor], y: [dealRate * 100, dealRate * 100], hoverinfo: 'skip',
      line: { color: theme.text, dash: 'dot', width: 1 }, opacity: 0.7,
    }];
    const layout: Partial<Layout> = {
      autosize: true, paper_bgcolor: theme.background, plot_bgcolor: theme.background,
      font: { family: theme.font, color: theme.secondary, size: 12 },
      margin: { l: 44, r: 10, t: 8, b: 20 }, hovermode: 'closest', dragmode: false,
      showlegend: true, legend: { orientation: 'h', x: 0, y: -0.12, yanchor: 'top', font: { size: width < 600 ? 10 : 11 } },
      hoverlabel: modernPlotLabel() ?? { bgcolor: theme.background, bordercolor: theme.grid, font: { color: theme.text } },
      xaxis: { ticksuffix: ' г.', showgrid: false, zeroline: false, showline: true,
        linecolor: theme.secondary, fixedrange: true },
      yaxis: { ticksuffix: '%', showgrid: true, gridcolor: theme.grid, griddash: 'dot', zeroline: false,
        showline: true, linecolor: theme.secondary, fixedrange: true, automargin: true },
    };
    return { data, layout };
  }, [curves, selectedId, dealRate, width]);

  if (error) return <p role="alert">График недоступен. Ставки и PV показаны в таблице.</p>;
  return <div role="img" aria-label="Ставки дисконтирования по срокам для каждой кривой" style={{ width: '100%', height: '100%' }}>
    <Plot data={figure.data} layout={figure.layout} config={plotConfig}
      style={{ width: '100%', height: '100%' }} onError={() => setError(true)} />
  </div>;
}
