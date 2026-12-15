import { requestCase1 } from './case1';

export type AssistantView = 'overview' | 'factors' | 'deals' | 'data' | 'deal' | 'generator';

export interface AssistantContext {
  view: AssistantView;
  run_id?: string;
  portfolio_id?: string;
  series_id?: string;
  scenario?: string;
  before?: string;
  after?: string;
  method?: 'direct' | 'model';
  history_series_id?: string;
  history_scenario?: string;
  history_before?: string;
  history_after?: string;
  deal_id?: string;
  payment_period?: 'before' | 'after';
  payment_currency?: string;
  sensitivity_source?: 'excel' | 'moex';
  sensitivity_snapshot?: string;
  curve_id?: string;
  sensitivity_scenario?: string;
}

export type AssistantSelection = Partial<Omit<AssistantContext, 'view'>>;
export type ReportAssistantContext = (selection: AssistantSelection | null, label?: string) => void;

export interface AssistantFocus {
  tool: string;
  deal_id?: string;
  direction?: 'absolute' | 'positive' | 'negative';
  metric?: 'auto' | 'pv' | 'dnpv';
  term?: string;
  limit?: number;
  scenario_id?: string;
  point?: 'before' | 'after' | 'delta';
}

export interface AssistantReply {
  answer: string;
  sources: { label: string; href?: string }[];
  mode: 'model' | 'local' | 'calculation';
  focus?: AssistantFocus;
  notice?: string;
}

export interface AssistantTurn {
  question: string;
  reply: AssistantReply;
}

export const assistantQuestionLimit = 1600;

// Only send the supported follow-up metadata back. Stored turns may be from an earlier release.
function followUp(focus?: AssistantFocus) {
  if (!focus) return;
  const { tool, deal_id, direction, metric, term, limit, scenario_id, point } = focus;
  if (typeof tool !== 'string' || !tool.trim() || tool.length > 32
    || (deal_id !== undefined && (typeof deal_id !== 'string' || !/^[1-9]\d{0,18}$/.test(deal_id)))
    || (direction !== undefined && !['absolute', 'positive', 'negative'].includes(direction))
    || (metric !== undefined && !['auto', 'pv', 'dnpv'].includes(metric))
    || (point !== undefined && !['before', 'after', 'delta'].includes(point))
    || (term !== undefined && (typeof term !== 'string' || !term.trim() || term.length > 16))
    || (limit !== undefined && (!Number.isInteger(limit) || limit < 1 || limit > 5))
    || (scenario_id !== undefined && (typeof scenario_id !== 'string' || !scenario_id.trim() || scenario_id.length > 160))) {
    return;
  }
  return { tool, deal_id, direction, metric, term, limit, scenario_id, point };
}

export function askAssistant(context: AssistantContext, history: AssistantTurn[], question: string, signal: AbortSignal) {
  const messages = history.slice(-4).flatMap(({ question: previousQuestion, reply }) => [
    { role: 'user', content: previousQuestion },
    { role: 'assistant', content: reply.answer.slice(0, 4000), focus: followUp(reply.focus) },
  ]);
  messages.push({ role: 'user', content: question });
  return requestCase1<AssistantReply>('/api/assistant/chat', signal, { context, messages });
}

export function sourceLink(href?: string) {
  if (href && /^(?:#(?:npv|dnpv-factors|portfolio-deals|data|deal|portfolio)(?:\?[^#]*)?|\/api\/assistant\/documents\/[a-z0-9-]+)$/.test(href)) {
    return href;
  }
}
