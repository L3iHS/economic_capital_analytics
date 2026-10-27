import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { loadDemoResult, scenarioOptions } from './demo';

describe('demo adapter', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('returns independent results so factor edits do not corrupt the next comparison', async () => {
    const firstRequest = loadDemoResult('growth');
    await vi.runAllTimersAsync();
    const first = await firstRequest;
    first.factors[0]!.value = 999;
    first.values.after = 999;
    first.checks[0]!.status = 'warning';
    const secondRequest = loadDemoResult('growth');
    await vi.runAllTimersAsync();
    const second = await secondRequest;
    expect(second.values.after).toBe(115);
    expect(second.factors[0]!.value).toBe(7);
    expect(second.checks[0]!.status).toBe('passed');
  });

  it('rejects an already aborted request immediately', async () => {
    const controller = new AbortController();
    controller.abort();
    await expect(loadDemoResult('growth', controller.signal)).rejects.toMatchObject({ name: 'AbortError' });
    expect(vi.getTimerCount()).toBe(0);
  });

  it('cancels an obsolete comparison and resolves the current one', async () => {
    const obsolete = new AbortController();
    const oldRequest = loadDemoResult('growth', obsolete.signal);
    const oldOutcome = oldRequest.catch((error: Error) => error);
    obsolete.abort();
    const currentRequest = loadDemoResult('decline');
    await vi.runAllTimersAsync();
    expect(await oldOutcome).toMatchObject({ name: 'AbortError' });
    expect((await currentRequest).id).toBe('decline');
    expect(vi.getTimerCount()).toBe(0);
  });

  it('observes cancellation between timer completion and result delivery', async () => {
    const controller = new AbortController();
    const request = loadDemoResult('growth', controller.signal);
    const outcome = request.catch((error: Error) => error);
    vi.advanceTimersByTime(280);
    controller.abort();
    expect(await outcome).toMatchObject({ name: 'AbortError' });
  });

  it('allows independent callers to load concurrently without sharing request state', async () => {
    const first = loadDemoResult('growth');
    const second = loadDemoResult('decline');
    await vi.runAllTimersAsync();
    expect((await first).id).toBe('growth');
    expect((await second).id).toBe('decline');
  });

  it('distinguishes empty data, insufficient attribution and adapter failure', async () => {
    const emptyRequest = loadDemoResult('empty');
    const insufficientRequest = loadDemoResult('insufficient-data');
    const errorRequest = loadDemoResult('error').catch((error: Error) => error);
    await vi.runAllTimersAsync();
    expect((await emptyRequest).values).toEqual({ before: null, after: null });
    expect((await insufficientRequest).values).toEqual({ before: 100, after: 115 });
    const failure = await errorRequest;
    expect(failure).toBeInstanceOf(Error);
    if (!(failure instanceof Error)) throw new Error('Expected adapter failure.');
    expect(failure.message).toContain('Демонстрационная ошибка');
  });

  it('rejects invalid scenario identifiers without silently using another fixture', async () => {
    await expect(loadDemoResult('missing')).rejects.toThrow('Неизвестный');
    await expect(loadDemoResult('__proto__')).rejects.toThrow('Неизвестный');
    expect(vi.getTimerCount()).toBe(0);
  });

  it('provides one unambiguous option ID per scenario', () => {
    const ids = scenarioOptions.map((option) => option.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toEqual(expect.arrayContaining(['growth', 'decline', 'near-zero', 'large-residual', 'insufficient-data', 'empty', 'error']));
  });
});
