import { useCallback, useEffect, useState } from 'react';
import { requestCase1 } from './case1';

export function case1Error(error: unknown) {
  return error instanceof Error ? error.message : 'Не удалось связаться с сервисом расчёта.';
}

export function useCase1Resource<T>(path: string | null, revision?: string) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ path: string; attempt: number; revision?: string; data?: T; error?: string }>();

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    requestCase1<T>(path, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult({ path, attempt, revision, data }); })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setResult({ path, attempt, revision, error: case1Error(error) });
      });
    return () => controller.abort();
  }, [path, attempt, revision]);

  const current = result?.path === path && result.attempt === attempt && result.revision === revision ? result : undefined;
  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  return { data: current?.data, error: current?.error, previous: result, retry };
}
