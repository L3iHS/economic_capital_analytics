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
  sensitivity_source?: 'excel' | 'moex';
  sensitivity_snapshot?: string;
  curve_id?: string;
  sensitivity_scenario?: string;
}

export type AssistantSelection = Partial<Omit<AssistantContext, 'view'>>;
export type ReportAssistantContext = (selection: AssistantSelection | null, label?: string) => void;

export interface AssistantReply {
  answer: string;
  sources: { label: string; href?: string }[];
  mode: 'model' | 'local';
  notice?: string;
}

export interface AssistantTurn {
  question: string;
  reply: AssistantReply;
}

export const assistantQuestionLimit = 1600;

export function askAssistant(context: AssistantContext, history: AssistantTurn[], question: string, signal: AbortSignal) {
  const messages = history.slice(-4).flatMap(({ question: previousQuestion, reply }) => [
    { role: 'user', content: previousQuestion },
    { role: 'assistant', content: reply.answer.slice(0, 4000) },
  ]);
  messages.push({ role: 'user', content: question });
  return requestCase1<AssistantReply>('/api/assistant/chat', signal, { context, messages });
}

export function sourceLink(href?: string) {
  if (href && /^(?:#(?:npv|dnpv-factors|portfolio-deals|data|deal|portfolio)(?:\?[^#]*)?|\/api\/assistant\/documents\/[a-z0-9-]+)$/.test(href)) {
    return href;
  }
}
