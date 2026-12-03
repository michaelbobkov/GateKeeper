import { Button, Text } from '@gravity-ui/uikit';
import { Table, type TableColumnConfig } from '@gravity-ui/uikit/legacy';
import { useCallback, useEffect, useState } from 'react';

import type { ApiClient } from '../api/client';
import type { ChangeSummary } from '../api/schemas';
import { formatCoverage, formatDate, formatScore, formatTests, shortId } from '../format';
import { ErrorAlert, Loading } from './Feedback';
import { StatusLabel } from './StatusLabel';

const PAGE_SIZE = 20;

const columns: TableColumnConfig<ChangeSummary>[] = [
  {
    id: 'change',
    name: 'Change',
    template: (item) => (
      <Text variant="code-1" title={item.change_id}>
        {shortId(item.change_id)}
      </Text>
    ),
  },
  { id: 'patchset', name: 'Patchset', align: 'end', template: (item) => item.latest_build.patchset },
  { id: 'status', name: 'Status', template: (item) => <StatusLabel status={item.latest_build.status} /> },
  {
    id: 'pylint',
    name: 'Pylint',
    align: 'end',
    template: (item) => formatScore(item.latest_build.pylint_score),
  },
  {
    id: 'coverage',
    name: 'Coverage',
    align: 'end',
    template: (item) => formatCoverage(item.latest_build.coverage),
  },
  {
    id: 'tests',
    name: 'Passed / failed / errors',
    align: 'end',
    template: (item) => formatTests(item.latest_build.tests),
  },
  { id: 'builds', name: 'Builds', align: 'end', template: (item) => item.build_count },
  { id: 'when', name: 'Last build', template: (item) => formatDate(item.latest_build.created_at) },
];

interface Props {
  api: ApiClient;
  onSelect: (changeId: string) => void;
}

export function ChangesView({ api, onSelect }: Props) {
  const [items, setItems] = useState<ChangeSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);

  const fetchPage = useCallback(
    (after: string | null) =>
      api.listChanges(after ? { limit: PAGE_SIZE, cursor: after } : { limit: PAGE_SIZE }).then(
        (page) => {
          setItems((previous) => (after ? [...previous, ...page.items] : page.items));
          setCursor(page.next_cursor);
          setLoading(false);
        },
        (e: unknown) => {
          setError(e);
          setLoading(false);
        },
      ),
    [api],
  );

  // State is only set in the promise callbacks, so the initial load does not re-render synchronously.
  useEffect(() => {
    void fetchPage(null);
  }, [fetchPage]);

  const loadMore = (after: string) => {
    setLoading(true);
    setError(null);
    void fetchPage(after);
  };

  return (
    <section className="gk-stack">
      {error ? <ErrorAlert error={error} /> : null}
      {items.length > 0 || !loading ? (
        <Table
          data={items}
          columns={columns}
          getRowDescriptor={(item) => ({ id: item.change_id })}
          onRowClick={(item) => onSelect(item.change_id)}
          emptyMessage="No builds yet. Reports appear here after the first Jenkins build."
          width="max"
        />
      ) : null}
      {loading ? <Loading /> : null}
      {cursor && !loading ? (
        <div>
          <Button
            view="outlined"
            onClick={() => {
              loadMore(cursor);
            }}
          >
            Load more
          </Button>
        </div>
      ) : null}
    </section>
  );
}
