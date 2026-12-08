import createPlotlyComponent from 'react-plotly.js/factory';
import Plotly from 'plotly.js-finance-dist-min';

export default createPlotlyComponent(Plotly);

export function observePlotSize(plot: HTMLElement) {
  let nearViewport = false;
  let stopped = false;
  let resizing = false;
  let previousWidth = 0;
  let previousHeight = 0;

  function resize() {
    if (stopped || resizing || !nearViewport || !plot.isConnected) return;
    const width = plot.clientWidth;
    const height = plot.clientHeight;
    if (!width || !height || (width === previousWidth && height === previousHeight)) return;
    previousWidth = width;
    previousHeight = height;
    resizing = true;
    // The window resize handler debounces redraws and waits for the drawer to stop.
    void Plotly.relayout(plot, { autosize: true }).catch(() => undefined).finally(() => {
      resizing = false;
      resize();
    });
  }

  const sizes = new ResizeObserver(resize);
  const visibility = new IntersectionObserver(([entry]) => {
    nearViewport = entry?.isIntersecting ?? false;
    resize();
  }, { rootMargin: '64px' });
  sizes.observe(plot);
  visibility.observe(plot);
  return () => {
    stopped = true;
    sizes.disconnect();
    visibility.disconnect();
  };
}
