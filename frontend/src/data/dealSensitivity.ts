import type { DealSensitivity } from '../domain/sensitivity';

/** Generated from the organiser workbook by
 * `python -m economic_capital.valuation sensitivity <xlsx> --output frontend/src/data/deal-sensitivity.json`.
 * The client only displays these numbers; it never recalculates PV.
 */
export async function loadReferenceSensitivity(): Promise<{ status: 'ready'; result: DealSensitivity }> {
  const { default: generated } = await import('./deal-sensitivity.json');
  return { status: 'ready', result: generated as DealSensitivity };
}

export async function loadMarketSensitivity(signal: AbortSignal): Promise<
  { status: 'ready'; result: DealSensitivity } | { status: 'missing'; message: string }
> {
  const response = await fetch('/api/deals/sensitivity/moex', { signal, cache: 'no-store' });
  if (response.ok) return { status: 'ready', result: await response.json() as DealSensitivity };
  const body = await response.json().catch(() => null) as
    { detail?: { code?: string; message?: string } } | null;
  const message = body?.detail?.message ?? 'Не удалось получить расчёт MOEX.';
  if (response.status === 404 && body?.detail?.code === 'market_snapshot_missing') {
    return { status: 'missing', message };
  }
  throw new Error(message);
}
