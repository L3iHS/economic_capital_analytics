import { useEffect, useState } from 'react';
import { requestCase1 } from './case1';

export function case1Error(error: unknown) {
  return error instanceof Error ? error.message : 'Не удалось связаться с сервисом расчёта.';
}

export function useCase1Resource<T>(path: string | null) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ path: string; attempt: number; data?: T; error?: string }>();

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    requestCase1<T>(path, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult({ path, attempt, data }); })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setResult({ path, attempt, error: case1Error(error) });
      });
    return () => controller.abort();
  }, [path, attempt]);

  const current = result?.path === path && result.attempt === attempt ? result : undefined;
  return { data: current?.data, error: current?.error, previous: result,
    retry: () => setAttempt((value) => value + 1) };
}
