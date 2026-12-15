import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AssistantContext, AssistantTurn } from './assistant';
import { readThreads, saveReply, threadKey, writeThreads } from './assistantHistory';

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
    writeThreads(saveReply(new Map(), key, turn));
    expect(readThreads().get(key)).toEqual([turn]);
  });

  it('ignores malformed data and keeps working with blocked storage', () => {
    vi.stubGlobal('sessionStorage', { getItem: () => '[["key",[{"question":"test"}]]]' });
    expect(readThreads().size).toBe(0);
    vi.stubGlobal('sessionStorage', undefined);
    const threads = saveReply(readThreads(), 'key', turn);
    expect(() => writeThreads(threads)).not.toThrow();
    expect(threads.get('key')).toEqual([turn]);
  });

  it('bounds history and keeps the most recently updated conversations', () => {
    let threads = new Map<string, AssistantTurn[]>();
    for (let i = 0; i < 10; i++) threads = saveReply(threads, String(i), turn);
    for (let i = 0; i < 13; i++) threads = saveReply(threads, '0', { ...turn, question: String(i) });
    threads = saveReply(threads, 'new', turn);
    expect(threads.size).toBe(10);
    expect(threads.has('1')).toBe(false);
    expect(threads.get('0')).toHaveLength(12);
    expect(threads.get('0')?.[0]?.question).toBe('1');
  });
});
