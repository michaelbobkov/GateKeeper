import { useEffect, useState } from 'react';

export type AsyncState<T> =
  { status: 'loading' } | { status: 'error'; error: unknown } | { status: 'success'; data: T };

type Settled<T> = Exclude<AsyncState<T>, { status: 'loading' }> & { source: () => Promise<T> };

/**
 * Runs `load` whenever it changes (memoise it with useCallback); ignores results of stale calls.
 * Loading is derived (the settled result belongs to an older `load`), so the effect never sets state synchronously.
 */
export function useAsync<T>(load: () => Promise<T>): AsyncState<T> {
  const [settled, setSettled] = useState<Settled<T> | null>(null);
  useEffect(() => {
    let active = true;
    load().then(
      (data) => {
        if (active) setSettled({ status: 'success', data, source: load });
      },
      (error: unknown) => {
        if (active) setSettled({ status: 'error', error, source: load });
      },
    );
    return () => {
      active = false;
    };
  }, [load]);
  if (settled?.source !== load) return { status: 'loading' };
  return settled.status === 'success'
    ? { status: 'success', data: settled.data }
    : { status: 'error', error: settled.error };
}
