import { useCallback, useEffect, useState } from 'react';

import { CHANGE_ID_PATTERN } from '../api/schemas';

export type UrlState = { view: 'changes'; change: string | null } | { view: 'flaky' };

function read(): UrlState {
  const params = new URLSearchParams(window.location.search);
  if (params.get('view') === 'flaky') {
    return { view: 'flaky' };
  }
  const change = params.get('change');
  return { view: 'changes', change: change && CHANGE_ID_PATTERN.test(change) ? change : null };
}

function toSearch(state: UrlState): string {
  if (state.view === 'flaky') return '?view=flaky';
  return state.change ? `?change=${state.change}` : '';
}

/** View state mirrored in the query string so links can be shared; back/forward buttons work. */
export function useUrlState(): [UrlState, (next: UrlState) => void] {
  const [state, setState] = useState<UrlState>(read);

  useEffect(() => {
    const onPop = () => setState(read());
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  const update = useCallback((next: UrlState) => {
    window.history.pushState(null, '', `${window.location.pathname}${toSearch(next)}`);
    setState(next);
  }, []);

  return [state, update];
}
