import type { Run } from './case1';
import { demoPortfolio } from './dnpvAnalysis';

const fields = ['run', 'portfolio', 'series', 'before', 'after', 'scenario'] as const;
export type PortfolioContext = Partial<Record<(typeof fields)[number], string>>;
export type AnalysisSelection = Required<Omit<PortfolioContext, 'run'>>;

export function readPortfolioContext(params: URLSearchParams): PortfolioContext {
  const context: PortfolioContext = {};
  for (const field of fields) {
    const value = params.get(field);
    if (value) context[field] = value;
  }
  return context;
}

export function contextForWorkspace(page: string, context: PortfolioContext): PortfolioContext {
  // The built-in factor example has no matching portfolio history or saved deals.
  return page !== 'dnpv-factors' && context.portfolio === demoPortfolio ? { run: context.run } : context;
}

export function workspaceHash(page: string, context: PortfolioContext, extras?: Record<string, string>) {
  const params = new URLSearchParams(extras);
  const selection = contextForWorkspace(page, context);
  for (const field of fields) {
    const value = selection[field];
    if (value) params.set(field, value);
  }
  return params.size ? `#${page}?${params}` : `#${page}`;
}

// The old control example had no selected portfolio deal. Never infer one from its focus.
export function migrateDealLink(hash: string) {
  if (hash !== '#deal' && !hash.startsWith('#deal?')) return hash;
  const params = new URLSearchParams(hash.slice('#deal'.length));
  const deal = params.get('deal');
  return workspaceHash('portfolio-deals', readPortfolioContext(params), deal ? { deal } : undefined);
}

export function contextFromRun(run: Run, scenario?: string): PortfolioContext {
  const { parameters, summary } = run;
  const uploaded = parameters.input === 'uploaded';
  return {
    run: run.id,
    portfolio: uploaded ? parameters.portfolio_id : undefined,
    series: summary?.history_series ?? (uploaded ? parameters.series : undefined),
    before: parameters.before_date,
    after: parameters.after_date,
    scenario,
  };
}

export function scenarioForRun(run: Run, selected?: string) {
  const scenarios = run.summary?.market?.scenarios ?? run.summary?.curve_source?.scenarios ?? {};
  if (selected && Object.hasOwn(scenarios, selected)) return selected;
  const custom = Object.keys(scenarios).find(id => id.startsWith('custom-'));
  if (custom && run.summary?.dnpv?.[custom]) return custom;
  return Object.keys(run.summary?.dnpv ?? {}).find((id) => Object.hasOwn(scenarios, id))
    ?? Object.keys(scenarios)[0];
}

export function contextForAnalysis(context: PortfolioContext, selection: AnalysisSelection) {
  const sameComparison = context.portfolio === selection.portfolio && context.series === selection.series
    && context.before === selection.before && context.after === selection.after;
  return { ...selection, run: sameComparison ? context.run : undefined };
}
