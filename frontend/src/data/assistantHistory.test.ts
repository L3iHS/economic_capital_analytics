import { afterEach, describe, expect, it, vi } from 'vitest';
import { askAssistant, sourceLink } from './assistant';
import type { AssistantContext, AssistantTurn } from './assistant';
import { newThreadKey, readThreads, saveReply, selectThread, threadKey, threadsFor, writeThreads } from './assistantHistory';

const selection: AssistantContext = { view: 'factors', portfolio_id: 'sample', scenario: 'up' };
const turn: AssistantTurn = {
  question: 'Что изменилось?',
  reply: { mode: 'model', answer: 'Ответ', sources: [{ label: 'Расчёт', href: '#dnpv-factors' }] },
};

describe('assistant history', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('keeps replies scoped to the selection regardless of field order', () => {
    const key = threadKey(selection);
    expect(threadKey({ scenario: 'up', portfolio_id: 'sample', view: 'factors' })).toBe(key);
    for (const change of [{ portfolio_id: 'other' }, { scenario: 'down' }, { after: '2024-01-01' }]) {
      expect(threadKey({ ...selection, ...change })).not.toBe(key);
    }
    let data: string | null = null;
    vi.stubGlobal('sessionStorage', {
      getItem: () => data,
      setItem: (_: string, value: string) => { data = value; },
    });
    writeThreads(saveReply(selectThread(new Map(), key), key, turn));
    expect(readThreads().get(key)).toEqual([turn]);
  });

  it('ignores malformed data and keeps working with blocked storage', () => {
    vi.stubGlobal('sessionStorage', { getItem: () => '[["key",[{"question":"test"}]]]' });
    expect(readThreads().size).toBe(0);
    vi.stubGlobal('sessionStorage', undefined);
    const threads = saveReply(selectThread(readThreads(), 'key'), 'key', turn);
    expect(() => writeThreads(threads)).not.toThrow();
    expect(threads.get('key')).toEqual([turn]);
  });

  it('bounds history and keeps the most recently updated conversations', () => {
    let threads = new Map<string, AssistantTurn[]>();
    for (let i = 0; i < 10; i++) threads = saveReply(selectThread(threads, String(i)), String(i), turn);
    threads = selectThread(threads, '0');
    for (let i = 0; i < 13; i++) threads = saveReply(threads, '0', { ...turn, question: String(i) });
    threads = saveReply(selectThread(threads, 'new'), 'new', turn);
    expect(threads.size).toBe(10);
    expect(threads.has('1')).toBe(false);
    expect(threads.get('0')).toHaveLength(12);
    expect(threads.get('0')?.[0]?.question).toBe('1');
    expect(saveReply(threads, '1', turn)).toBe(threads);
  });

  it('keeps new chats independent and routes a late response to its original conversation', () => {
    const key = threadKey(selection);
    const other = threadKey({ ...selection, scenario: 'other' });
    const fresh = newThreadKey(key);
    const storage = new Map<string, string>();
    vi.stubGlobal('sessionStorage', {
      getItem: (name: string) => storage.get(name),
      setItem: (name: string, value: string) => storage.set(name, value),
    });
    let threads = selectThread(new Map(), key);
    threads = selectThread(threads, fresh);
    threads = saveReply(threads, key, turn);
    threads = selectThread(threads, other);
    writeThreads(threads);
    threads = readThreads();
    expect(threadsFor(threads, key)).toEqual([fresh, key]);
    expect(threads.get(fresh)).toEqual([]);
    expect(threadsFor(threads, other)).toEqual([other]);
    threads = saveReply(threads, fresh, { ...turn, question: 'Отдельный вопрос' });
    writeThreads(selectThread(threads, key));
    expect(threadsFor(readThreads(), key)).toEqual([key, fresh]);
    expect(readThreads().get(key)).toEqual([turn]);
    expect(readThreads().get(fresh)?.[0]?.question).toBe('Отдельный вопрос');
  });

  it('restores calculation focus only for the originating report, deal and currency', async () => {
    const context: AssistantContext = { view: 'deals', run_id: 'a'.repeat(32), payment_period: 'after', payment_currency: 'USD' };
    const focus = { tool: 'deals', deal_id: '1023', direction: 'negative', metric: 'dnpv', limit: 1 } as const;
    const link = '#portfolio-deals?run=' + context.run_id + '&deal=1023';
    const calculation: AssistantTurn = {
      question: 'Какая сделка дала самый большой отрицательный вклад?',
      reply: { mode: 'calculation', answer: 'Сделка №1023', sources: [{ label: 'Сделка', href: link }], focus },
    };
    const key = threadKey(context);
    const threads = saveReply(selectThread(new Map(), key), key, calculation);
    for (const change of [{ payment_currency: 'RUB' }, { payment_period: 'before' }, { deal_id: '1023' },
      { view: 'overview' }, { run_id: 'b'.repeat(32) }] as const) {
      expect(threads.has(threadKey({ ...context, ...change }))).toBe(false);
    }
    vi.stubGlobal('sessionStorage', { getItem: () => JSON.stringify([...threads]) });
    const restored = readThreads().get(key) ?? [];
    expect(restored).toEqual([calculation]);
    expect(sourceLink(restored[0]?.reply.sources[0]?.href)).toBe(link);
    const request = vi.fn<typeof fetch>().mockResolvedValue(Response.json(turn.reply));
    vi.stubGlobal('fetch', request);
    await askAssistant(context, restored, 'А почему?', new AbortController().signal);
    expect(JSON.parse(String(request.mock.calls[0]?.[1]?.body))).toEqual({
      context, messages: [
        { role: 'user', content: calculation.question },
        { role: 'assistant', content: calculation.reply.answer, focus },
        { role: 'user', content: 'А почему?' },
      ],
    });
  });

  it('forwards only the last four turns with their own valid metadata', async () => {
    const request = vi.fn<typeof fetch>().mockResolvedValue(Response.json(turn.reply));
    vi.stubGlobal('fetch', request);
    const focus = { tool: 'curve', term: '3m', scenario_id: 'moex-steepener' };
    const history = [turn, turn, ...[{ ...focus, run_id: 'other' }, { tool: 'deals', deal_id: '0' }, { tool: 'deals', limit: 10 }]
      .map((item) => ({ ...turn, reply: { ...turn.reply, focus: item } }))];
    await askAssistant(selection, history, 'Дальше', new AbortController().signal);
    const { messages } = JSON.parse(String(request.mock.calls[0]?.[1]?.body));
    expect(messages).toHaveLength(9);
    expect(messages[3].focus).toEqual(focus);
    expect(messages.filter((entry: object) => 'focus' in entry)).toHaveLength(1);
  });

  it('allows only local dashboard and methodology links', () => {
    expect(sourceLink('/api/assistant/documents/market-curves')).toBe('/api/assistant/documents/market-curves');
    expect(sourceLink('https://external.example')).toBeUndefined();
    expect(sourceLink('/api/assistant/documents/../chat')).toBeUndefined();
    expect(sourceLink('#deal?focus=deal-scenario-principal-up')).toBeUndefined();
    expect(sourceLink('#other')).toBeUndefined();
  });
});
