import { ArrowLeft } from '@gravity-ui/icons';
import { Button, Icon, Text } from '@gravity-ui/uikit';
import { Table, type TableColumnConfig } from '@gravity-ui/uikit/legacy';
import { Suspense, lazy, useCallback } from 'react';

import type { ApiClient } from '../api/client';
import type { Build } from '../api/schemas';
import { useAsync } from '../hooks/useAsync';
import {
  GATES,
  formatCoverage,
  formatDate,
  formatDuration,
  formatScore,
  formatTests,
  shortId,
} from '../format';
import { ErrorAlert, Loading } from './Feedback';
import { StatusLabel } from './StatusLabel';

// The charts bundle loads only when a change is opened (spec dashboard.md §9).
const TrendChart = lazy(() => import('./TrendChart'));

const columns: TableColumnConfig<Build>[] = [
  { id: 'id', name: 'Build', template: (b) => `#${b.id}` },
  { id: 'patchset', name: 'Patchset', align: 'end', template: (b) => b.patchset },
  { id: 'commit', name: 'Commit', template: (b) => <Text variant="code-1">{shortId(b.commit_sha, 8)}</Text> },
  { id: 'status', name: 'Status', template: (b) => <StatusLabel status={b.status} /> },
  { id: 'pylint', name: 'Pylint', align: 'end', template: (b) => formatScore(b.pylint_score) },
  { id: 'coverage', name: 'Coverage', align: 'end', template: (b) => formatCoverage(b.coverage) },
  { id: 'tests', name: 'Passed / failed / errors', align: 'end', template: (b) => formatTests(b.tests) },
  { id: 'duration', name: 'Duration', align: 'end', template: (b) => formatDuration(b.duration_s) },
  { id: 'when', name: 'Built', template: (b) => formatDate(b.created_at) },
];

interface Props {
  api: ApiClient;
  changeId: string;
  onBack: () => void;
}

export function ChangeDetail({ api, changeId, onBack }: Props) {
  const load = useCallback(() => api.changeBuilds(changeId), [api, changeId]);
  const state = useAsync(load);

  return (
    <section className="gk-stack">
      <div className="gk-row">
        <Button view="flat" onClick={onBack}>
          <Icon data={ArrowLeft} size={16} />
          All changes
        </Button>
        <Text variant="subheader-2" title={changeId}>
          Change {shortId(changeId, 12)}
        </Text>
      </div>
      <Text color="secondary">
        Gates: Pylint ≥ {GATES.pylint.toFixed(1)}, coverage ≥ {GATES.coverage} %, 0 failing tests.
      </Text>
      {state.status === 'loading' ? <Loading /> : null}
      {state.status === 'error' ? <ErrorAlert error={state.error} /> : null}
      {state.status === 'success' ? (
        <>
          <Suspense fallback={<Loading />}>
            <TrendChart builds={state.data.items} />
          </Suspense>
          <Table data={[...state.data.items].reverse()} columns={columns} width="max" />
        </>
      ) : null}
    </section>
  );
}
