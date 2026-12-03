// Mirrors api/openapi.yaml (#/components/schemas). Responses are validated at runtime (OWASP API10).
import { z } from 'zod';

export const CHANGE_ID_PATTERN = /^I[0-9a-f]{40}$/;
const changeId = z.string().regex(CHANGE_ID_PATTERN);
const commitSha = z.string().regex(/^[0-9a-f]{40}$/);
const isoDate = z.iso.datetime({ offset: true });

export const buildStatus = z.enum(['passed', 'failed']);

export const testCounts = z.strictObject({
  passed: z.number().int(),
  failed: z.number().int(),
  error: z.number().int(),
  skipped: z.number().int(),
});

export const buildSchema = z.strictObject({
  id: z.string(),
  change_id: changeId,
  patchset: z.number().int(),
  commit_sha: commitSha,
  status: buildStatus,
  pylint_score: z.number().nullable(),
  coverage: z.number().nullable(),
  duration_s: z.number(),
  created_at: isoDate,
  tests: testCounts,
});

export const changePageSchema = z.strictObject({
  items: z.array(
    z.strictObject({ change_id: changeId, build_count: z.number().int(), latest_build: buildSchema }),
  ),
  next_cursor: z.string().nullable(),
});

export const changeBuildsSchema = z.strictObject({
  change_id: changeId,
  items: z.array(buildSchema),
});

export const flakyTestsSchema = z.strictObject({
  window_days: z.number().int(),
  items: z.array(
    z.strictObject({
      test_name: z.string(),
      commit_sha: commitSha,
      change_id: changeId,
      passes: z.number().int(),
      failures: z.number().int(),
      last_seen: isoDate,
    }),
  ),
});

export const problemSchema = z.looseObject({
  title: z.string(),
  status: z.number().int(),
  detail: z.string().optional(),
  trace_id: z.string().optional(),
});

export type Build = z.infer<typeof buildSchema>;
export type ChangePage = z.infer<typeof changePageSchema>;
export type ChangeSummary = ChangePage['items'][number];
export type ChangeBuilds = z.infer<typeof changeBuildsSchema>;
export type FlakyTests = z.infer<typeof flakyTestsSchema>;
export type FlakyTest = FlakyTests['items'][number];
