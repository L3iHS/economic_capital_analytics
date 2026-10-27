import type { AnalysisResult, DemoScenarioOption } from '../domain/types';
import { demoResults } from './scenarios';

export const scenarioOptions: DemoScenarioOption[] = [
  { id: 'growth', label: 'Январь → Февраль', description: 'Рост 100 → 115; четыре вклада и остаток +4.' },
  { id: 'decline', label: 'Февраль → Март · снижение', description: 'Снижение 115 → 100; есть отрицательные и положительные вклады.' },
  { id: 'near-zero', label: 'Март → Апрель · почти без изменения', description: 'Вклады почти компенсируют друг друга; проценты скрыты.' },
  { id: 'large-residual', label: 'Апрель → Май · большой остаток', description: 'Большая часть изменения остаётся нераспределённой.' },
  { id: 'insufficient-data', label: 'Май → Июнь · недостаточно данных', description: 'Итоги измерены, вклады и остаток неизвестны.' },
  { id: 'empty', label: 'Июнь → Июль · нет данных', description: 'Пустой результат: значения периодов отсутствуют.' },
  { id: 'error', label: 'Июль → Август · ошибка загрузки', description: 'Демонстрация ошибки адаптера с возможностью повторить запрос.' },
];

function abortError(): Error {
  const error = new Error('Загрузка отменена.');
  error.name = 'AbortError';
  return error;
}

/** Delayed local adapter lets the UI exercise loading and cancellation states.
 * The caller must abort or ignore a superseded request before applying it.
 */
export async function loadDemoResult(id: string, signal?: AbortSignal): Promise<AnalysisResult> {
  if (signal?.aborted) throw abortError();
  if (!scenarioOptions.some((option) => option.id === id)) {
    throw new Error(`Неизвестный демонстрационный сценарий: ${id}`);
  }

  await new Promise<void>((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
      reject(abortError());
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, 280);
    signal?.addEventListener('abort', onAbort, { once: true });
  });

  // Cancellation can happen between timer resolution and this continuation.
  if (signal?.aborted) throw abortError();
  if (id === 'error') throw new Error('Демонстрационная ошибка загрузки.');
  // The option list also contains an intentional error, handled above.
  const result = demoResults[id as keyof typeof demoResults];
  if (!result) throw new Error(`Нет результата для демонстрационного сценария: ${id}`);
  return structuredClone(result);
}
