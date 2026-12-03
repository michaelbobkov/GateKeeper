import { describe, expect, it, vi } from 'vitest';

import { ApiError, createApiClient } from '../src/api/client';
import { parseConfig } from '../src/config';
import { CHANGE_A, changeBuilds, changePage, flakyTests } from './fixtures';

const BASE = 'https://worker.example.test';

function jsonResponse(body: unknown, status = 200, type = 'application/json'): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': type } });
}

describe('api client', () => {
  // UNIT-D2
  it('builds URLs from the base URL and encodes parameters', async () => {
    const fetchMock = vi.fn((_input: string, _init?: RequestInit) =>
      Promise.resolve(jsonResponse(changePage)),
    );
    const client = createApiClient(BASE, fetchMock);

    await client.listChanges({ limit: 20, cursor: 'a+b/c=' });
    expect(fetchMock.mock.calls[0]?.[0]).toBe(`${BASE}/v1/changes?limit=20&cursor=a%2Bb%2Fc%3D`);

    fetchMock.mockResolvedValueOnce(jsonResponse(changeBuilds));
    await client.changeBuilds(CHANGE_A);
    expect(fetchMock.mock.calls[1]?.[0]).toBe(`${BASE}/v1/changes/${CHANGE_A}/builds?limit=100`);

    fetchMock.mockResolvedValueOnce(jsonResponse(flakyTests));
    await client.flakyTests();
    expect(fetchMock.mock.calls[2]?.[0]).toBe(`${BASE}/v1/flaky-tests?limit=50`);
  });

  it('does not send credentials', async () => {
    const fetchMock = vi.fn((_input: string, _init?: RequestInit) =>
      Promise.resolve(jsonResponse(flakyTests)),
    );
    await createApiClient(BASE, fetchMock).flakyTests();
    expect(fetchMock.mock.calls[0]?.[1]?.credentials).toBe('omit');
  });

  it('rejects change ids that are not Gerrit Change-Ids', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse(changeBuilds)));
    await expect(createApiClient(BASE, fetchMock).changeBuilds('../../v1/reports')).rejects.toThrow(ApiError);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('turns problem responses into ApiError with the trace id', async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        jsonResponse(
          { type: 'urn:gatekeeper:problem:not-found', title: 'Not Found', status: 404, trace_id: 'abc-123' },
          404,
          'application/problem+json',
        ),
      ),
    );
    const error = await createApiClient(BASE, fetchMock)
      .changeBuilds(CHANGE_A)
      .catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 404, traceId: 'abc-123', message: 'Not Found' });
  });

  it('handles non-JSON errors and network failures', async () => {
    const htmlError = vi.fn(() => Promise.resolve(new Response('<h1>Bad gateway</h1>', { status: 502 })));
    await expect(createApiClient(BASE, htmlError).flakyTests()).rejects.toMatchObject({ status: 502 });

    const offline = vi.fn(() => Promise.reject(new TypeError('Failed to fetch')));
    await expect(createApiClient(BASE, offline).flakyTests()).rejects.toMatchObject({ status: 0 });
  });

  // UNIT-D1
  it('rejects payloads that do not match the contract', async () => {
    const broken = { ...changePage, items: [{ change_id: 'x', build_count: 'many' }] };
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse(broken)));
    await expect(createApiClient(BASE, fetchMock).listChanges({ limit: 20 })).rejects.toThrow(
      /unexpected response/i,
    );
  });
});

describe('config', () => {
  // UNIT-D6
  it('accepts https and localhost URLs and strips a trailing slash', () => {
    expect(parseConfig({ VITE_API_BASE_URL: `${BASE}/` }).apiBaseUrl).toBe(BASE);
    expect(parseConfig({ VITE_API_BASE_URL: 'http://localhost:8787' }).apiBaseUrl).toBe(
      'http://localhost:8787',
    );
  });

  it.each([
    {},
    { VITE_API_BASE_URL: '' },
    { VITE_API_BASE_URL: 'http://evil.example' },
    { VITE_API_BASE_URL: 'nope' },
  ])('rejects %o', (env) => {
    expect(() => parseConfig(env)).toThrow(/VITE_API_BASE_URL/);
  });
});
