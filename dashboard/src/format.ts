import type { Build } from './api/schemas';

export const EMPTY = '—';

export const GATES = { pylint: 9.0, coverage: 80 } as const;

export const shortId = (id: string, length = 9): string => id.slice(0, length);

export const formatScore = (score: number | null): string => (score === null ? EMPTY : score.toFixed(2));

export const formatCoverage = (coverage: number | null): string =>
  coverage === null ? EMPTY : `${coverage.toFixed(1)} %`;

export const formatTests = (tests: Build['tests']): string =>
  `${String(tests.passed)} / ${String(tests.failed)} / ${String(tests.error)}`;

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });

export const formatDate = (iso: string): string => dateFormat.format(new Date(iso));

export const formatDuration = (seconds: number): string =>
  seconds < 60 ? `${seconds.toFixed(0)} s` : `${(seconds / 60).toFixed(1)} min`;
