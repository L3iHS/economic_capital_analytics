import { useState } from 'react';
import { runPath } from './case1';
import type { PaymentPeriod, PortfolioPaymentOverview } from './case1';
import { useCase1Resource } from './useCase1Resource';

// Keep the chat and the payment table on the same currency when a report date changes.
export function usePortfolioPayments(runId: string, period: PaymentPeriod) {
  const [selectedCurrency, setCurrency] = useState<string>();
  const { data, error, retry } = useCase1Resource<PortfolioPaymentOverview>(
    `${runPath(runId)}/payment-overview?period=${period}`,
  );
  const overview = data?.currencies.find((item) => item.currency === selectedCurrency) ?? data?.currencies[0];
  const paymentCurrency = data && data.currencies.length > 1 ? overview?.currency : undefined;
  return { data, error, retry, overview, paymentCurrency, setCurrency };
}
