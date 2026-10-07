import { useMemo, useState, useSyncExternalStore } from 'react';
import createPlotlyComponent from 'react-plotly.js/factory';
import Plotly from 'plotly.js-finance-dist-min';
import type { Annotation, Data, Layout } from 'plotly.js';
import type { AnalysisResult } from '../domain/types';
import { deriveOverview, formatSigned, formatValue } from '../domain/analysis';

const Plot = createPlotlyComponent(Plotly);

function subscribeResize(callback: () => void) {
  window.addEventListener('resize', callback);
  return () => window.removeEventListener('resize', callback);
}
function viewportWidth() { return window.innerWidth; }

function themeValue(name: string, fallback: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

export default function WaterfallChart({ result, selectedKey, onSelect }: {
  result: AnalysisResult; selectedKey: string | null; onSelect: (key: string) => void;
}) {
  const width = useSyncExternalStore(subscribeResize, viewportWidth, () => 1440);
  const [error, setError] = useState(false);
  const figure = useMemo(() => {
    const overview = deriveOverview(result);
    const residual = result.residual ?? 0;
    const keys = ['start', ...result.factors.map((factor) => `factor:${factor.id}`), 'residual', 'total'];
    const names = ['Начало', ...result.factors.map((factor) => factor.name), 'Остаток', 'Итого'];
    const values = [0, ...result.factors.map((factor) => factor.value), residual, 0];
    const labels = ['0', ...result.factors.map((factor) => formatSigned(factor.value)), '', formatSigned(overview.delta)];
    const textColor = themeValue('--color-text', '#E5E1DB');
    const secondary = themeValue('--color-secondary', '#B2ADA5');
    const grid = themeValue('--color-rule', '#48433E');
    const bg = themeValue('--color-background', '#2B2927');
    const fontFamily = themeValue('--font-sans', 'Arial, sans-serif');
    const positive = themeValue('--color-positive', '#B9B4AA');
    const negative = themeValue('--color-negative', '#A19390');
    const residualColor = themeValue('--color-residual', '#7D7972');
    const totalColor = themeValue('--color-total', '#D4CFC5');
    const customdata = keys.map((key, index) => [key, names[index]!, index === keys.length - 1
      ? formatSigned(overview.delta) : formatSigned(values[index]!)]);
    const data: Data[] = [{
      type: 'waterfall', x: keys, y: values,
      measure: ['absolute', ...result.factors.map(() => 'relative' as const), 'relative', 'total'],
      text: overview.nearZero ? [] : labels, textposition: 'outside',
      textfont: { color: textColor, size: width < 600 ? 12 : 15 },
      customdata, hovertemplate: `<b>%{customdata[1]}</b><br>%{customdata[2]} ${result.metric.unit}<extra></extra>`,
      increasing: { marker: { color: positive } },
      decreasing: { marker: { color: negative } },
      totals: { marker: { color: totalColor } },
      connector: { line: { color: secondary, width: 1, dash: 'dot' } },
      cliponaxis: false,
    }, {
      type: 'bar', x: ['residual'], y: [Math.abs(residual)],
      base: [Math.min(overview.factorTotal ?? 0, (overview.factorTotal ?? 0) + residual)],
      width: 0.64, marker: { color: residualColor },
      text: [formatSigned(residual)], textposition: 'outside', textfont: { color: textColor, size: width < 600 ? 12 : 15 },
      customdata: [['residual', 'Остаток', formatSigned(residual)]],
      hovertemplate: `<b>Остаток</b><br>%{customdata[2]} ${result.metric.unit}<extra></extra>`,
      cliponaxis: false,
    }];
    let cumulative = 0;
    const extremes = [0];
    const annotations: Partial<Annotation>[] = [];
    for (const [index, value] of [...result.factors.map((factor) => factor.value), residual].entries()) {
      const midpoint = cumulative + value / 2;
      cumulative += value;
      extremes.push(cumulative);
      if (overview.nearZero && index < result.factors.length) annotations.push({
        x: keys[index + 1], y: midpoint, xref: 'x', yref: 'y',
        text: formatSigned(value), showarrow: false,
        font: { color: bg, size: width < 1000 ? 10 : 12 },
      });
    }
    if (overview.nearZero) annotations.push(...[
      { x: 'start', y: 0, text: '0', xanchor: 'left' as const, yshift: 8 },
      { x: 'total', y: cumulative, text: formatSigned(overview.delta), xanchor: 'right' as const, yshift: 24 },
    ].map((label) => ({ ...label, xref: 'x' as const, yref: 'y' as const,
      yanchor: 'bottom' as const, showarrow: false,
      font: { color: textColor, size: width < 1000 ? 10 : 12 },
    })));
    const minimum = Math.min(...extremes);
    const maximum = Math.max(...extremes);
    const span = Math.max(maximum - minimum, 1);
    const selectedIndex = selectedKey ? keys.indexOf(selectedKey) : -1;
    const layout: Partial<Layout> = {
      autosize: true, paper_bgcolor: bg, plot_bgcolor: bg,
      font: { family: fontFamily, color: secondary, size: 13 },
      margin: { l: 44, r: 10, t: 20, b: width < 600 ? 72 : 40 },
      showlegend: false, hovermode: 'closest', dragmode: false,
      waterfallgap: 0.36, barmode: 'overlay',
      annotations,
      hoverlabel: { bgcolor: '#302E2B', bordercolor: grid, font: { color: textColor } },
      xaxis: { type: 'category', categoryorder: 'array', categoryarray: keys,
        tickvals: keys, ticktext: names, tickangle: width < 600 ? -35 : 0,
        tickfont: { size: width < 600 ? 11 : 13 }, showgrid: false, zeroline: false,
        showline: true, linecolor: secondary, fixedrange: true, automargin: true },
      yaxis: { range: [minimum < 0 ? minimum - span * 0.12 : 0, maximum + span * 0.28],
        nticks: 5, showgrid: true, gridcolor: grid, griddash: 'dot', gridwidth: 1,
        zeroline: true, zerolinecolor: secondary, zerolinewidth: 1,
        showline: true, linecolor: secondary, fixedrange: true, automargin: true },
      shapes: selectedIndex >= 0 ? [{ type: 'rect', xref: 'x', yref: 'paper',
        x0: selectedIndex - 0.42, x1: selectedIndex + 0.42, y0: 0, y1: 1,
        fillcolor: 'rgba(229,225,219,0.035)', line: { color: totalColor, width: 1 }, layer: 'below' }] : [],
    };
    return { data, layout };
  }, [result, selectedKey, width]);

  if (error) return <p role="alert">График недоступен. Вклады показаны в таблице.</p>;
  return <div role="img" aria-label={`Разложение изменения ${result.metric.name}. Для выбора фактора клавиатурой используйте таблицу.`}
    style={{ width: '100%', height: '100%' }}>
    <Plot data={figure.data} layout={figure.layout}
      config={{ displayModeBar: false, displaylogo: false, responsive: true, scrollZoom: false, locale: 'ru' }}
      style={{ width: '100%', height: '100%' }} useResizeHandler onError={() => setError(true)}
      onClick={(event: { points?: { customdata?: unknown }[] }) => {
        const custom = event.points?.[0]?.customdata;
        if (Array.isArray(custom) && typeof custom[0] === 'string'
          && (custom[0].startsWith('factor:') || custom[0] === 'residual')) onSelect(custom[0]);
      }} />
    <span style={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden', clipPath: 'inset(50%)' }}>
      Изменение: {formatValue(deriveOverview(result).delta)} {result.metric.unit}
    </span>
  </div>;
}
