import { Text } from '@gravity-ui/uikit';
import { Table, type TableColumnConfig } from '@gravity-ui/uikit/legacy';
import { useCallback } from 'react';

import type { ApiClient } from '../api/client';
import type { FlakyTest } from '../api/schemas';
import { useAsync } from '../hooks/useAsync';
import { formatDate, shortId } from '../format';
import { ErrorAlert, Loading } from './Feedback';

const columns: TableColumnConfig<FlakyTest>[] = [
  { id: 'test', name: 'Test', template: (t) => <Text variant="code-1">{t.test_name}</Text> },
  { id: 'change', name: 'Change', template: (t) => <span title={t.change_id}>{shortId(t.change_id)}</span> },
  { id: 'commit', name: 'Commit', template: (t) => <Text variant="code-1">{shortId(t.commit_sha, 8)}</Text> },
  { id: 'passes', name: 'Passes', align: 'end', template: (t) => t.passes },
  { id: 'failures', name: 'Failures', align: 'end', template: (t) => t.failures },
  { id: 'last', name: 'Last seen', template: (t) => formatDate(t.last_seen) },
];

export function FlakyView({ api }: { api: ApiClient }) {
  const load = useCallback(() => api.flakyTests(), [api]);
  const state = useAsync(load);

  if (state.status === 'loading') return <Loading />;
  if (state.status === 'error') return <ErrorAlert error={state.error} />;
  return (
    <section className="gk-stack">
      <Text color="secondary">
        Tests that both passed and failed on the same commit in the last {state.data.window_days} days.
      </Text>
      <Table
        data={state.data.items}
        columns={columns}
        getRowDescriptor={(t) => ({ id: `${t.test_name}@${t.commit_sha}` })}
        emptyMessage="No flaky tests found."
        width="max"
      />
    </section>
  );
}
