/// <reference types="vite/client" />

declare module 'plotly.js-finance-dist-min' {
  import type * as Plotly from 'plotly.js';
  const plotly: typeof Plotly;
  export default plotly;
}
