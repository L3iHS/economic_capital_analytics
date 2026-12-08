import { useEffect, useRef, useState } from 'react';
import type { ComponentProps } from 'react';

type Runtime = typeof import('./plotRuntime');

export default function Plot(props: ComponentProps<Runtime['default']>) {
  const [runtime, setRuntime] = useState<Runtime | null>();
  const stopObserving = useRef<() => void>(null);
  useEffect(() => {
    let mounted = true;
    import('./plotRuntime').then(
      (module) => { if (mounted) setRuntime(module); },
      () => { if (mounted) setRuntime(null); },
    );
    return () => { mounted = false; };
  }, []);

  if (runtime === null) return <p role="alert">Не удалось загрузить график.</p>;
  if (!runtime) return <p role="status">Загрузка графика…</p>;
  const PlotlyChart = runtime.default;
  return <PlotlyChart {...props}
    onInitialized={(figure, plot) => {
      stopObserving.current?.();
      stopObserving.current = runtime.observePlotSize(plot);
      props.onInitialized?.(figure, plot);
    }}
    onPurge={(figure, plot) => {
      stopObserving.current?.();
      stopObserving.current = null;
      props.onPurge?.(figure, plot);
    }} />;
}
