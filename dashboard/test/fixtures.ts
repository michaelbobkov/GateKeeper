import type { ApiClient } from '../src/api/client';
import type { Build, ChangePage, ChangeBuilds, FlakyTests } from '../src/api/schemas';

export const CHANGE_A = `I${'a'.repeat(40)}`;
export const CHANGE_B = `I${'b'.repeat(40)}`;

export function build(overrides: Partial<Build> = {}): Build {
  return {
    id: '1',
    change_id: CHANGE_A,
    patchset: 1,
    commit_sha: '1'.repeat(40),
    status: 'passed',
    pylint_score: 9.5,
    coverage: 85.25,
    duration_s: 42,
    created_at: '2026-12-03T10:00:00Z',
    tests: { passed: 10, failed: 0, error: 0, skipped: 1 },
    ...overrides,
  };
}

export const changePage: ChangePage = {
  items: [
    { change_id: CHANGE_A, build_count: 2, latest_build: build({ id: '2', patchset: 2 }) },
    {
      change_id: CHANGE_B,
      build_count: 1,
      latest_build: build({
        id: '3',
        change_id: CHANGE_B,
        status: 'failed',
        pylint_score: null,
        coverage: 71,
        tests: { passed: 3, failed: 2, error: 1, skipped: 0 },
      }),
    },
  ],
  next_cursor: null,
};

export const changeBuilds: ChangeBuilds = {
  change_id: CHANGE_A,
  items: [build({ id: '1', pylint_score: 8.5, coverage: 78 }), build({ id: '2', patchset: 2 })],
};

export const flakyTests: FlakyTests = {
  window_days: 30,
  items: [
    {
      test_name: 'tests.unit.test_x::test_sometimes',
      commit_sha: '1'.repeat(40),
      change_id: CHANGE_A,
      passes: 3,
      failures: 1,
      last_seen: '2026-12-03T10:00:00Z',
    },
  ],
};

export function fakeApi(overrides: Partial<ApiClient> = {}): ApiClient {
  return {
    listChanges: () => Promise.resolve(changePage),
    changeBuilds: () => Promise.resolve(changeBuilds),
    flakyTests: () => Promise.resolve(flakyTests),
    ...overrides,
  };
}
