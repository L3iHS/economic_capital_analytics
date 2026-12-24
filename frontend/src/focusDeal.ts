import { useLayoutEffect, useRef } from 'react';

export function focusDeal() {
  const heading = document.getElementById('selected-deal');
  heading?.focus({ preventScroll: true });
  heading?.scrollIntoView({ block: 'start' });
}

// Wait for the list and the detail to take up space, but don't jump on payment pagination.
export function useInitialDealFocus(ready: boolean) {
  const revealed = useRef(false);
  useLayoutEffect(() => {
    if (!ready || revealed.current) return;
    revealed.current = true;
    focusDeal();
  }, [ready]);
}
