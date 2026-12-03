// Read-only client for the GateKeeper API (through the Worker). Every response is validated with zod.
import type { z } from 'zod';

import {
  CHANGE_ID_PATTERN,
  type ChangeBuilds,
  type ChangePage,
  type FlakyTests,
  changeBuildsSchema,
  changePageSchema,
  flakyTestsSchema,
  problemSchema,
} from './schemas';

const TIMEOUT_MS = 10_000;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly traceId?: string,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export interface ApiClient {
  listChanges(params: { limit: number; cursor?: string }): Promise<ChangePage>;
  changeBuilds(changeId: string, limit?: number): Promise<ChangeBuilds>;
  flakyTests(limit?: number): Promise<FlakyTests>;
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

async function errorFrom(response: Response): Promise<ApiError> {
  const parsed = problemSchema.safeParse(await response.json().catch(() => null));
  return parsed.success
    ? new ApiError(response.status, parsed.data.title, parsed.data.trace_id)
    : new ApiError(response.status, `Request failed (HTTP ${String(response.status)})`);
}

export function createApiClient(
  baseUrl: string,
  fetchImpl: FetchLike = (input, init) => fetch(input, init),
): ApiClient {
  async function get<T>(
    path: string,
    params: Record<string, string | number | undefined>,
    schema: z.ZodType<T>,
  ) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined) {
        query.set(key, String(value));
      }
    }
    let response: Response;
    try {
      response = await fetchImpl(`${baseUrl}${path}?${query.toString()}`, {
        method: 'GET',
        credentials: 'omit',
        headers: { Accept: 'application/json' },
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
    } catch {
      throw new ApiError(0, 'The API could not be reached.');
    }
    if (!response.ok) {
      throw await errorFrom(response);
    }
    const parsed = schema.safeParse(await response.json().catch(() => null));
    if (!parsed.success) {
      throw new ApiError(response.status, 'Unexpected response from the API.');
    }
    return parsed.data;
  }

  return {
    listChanges: ({ limit, cursor }) => get('/v1/changes', { limit, cursor }, changePageSchema),
    changeBuilds: (changeId, limit = 100) => {
      if (!CHANGE_ID_PATTERN.test(changeId)) {
        return Promise.reject(new ApiError(400, 'Invalid change id.'));
      }
      return get(`/v1/changes/${changeId}/builds`, { limit }, changeBuildsSchema);
    },
    flakyTests: (limit = 50) => get('/v1/flaky-tests', { limit }, flakyTestsSchema),
  };
}
