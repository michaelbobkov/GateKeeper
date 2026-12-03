import { describe, expect, it, vi } from 'vitest';

import { handle } from '../src/index';
import { verifySignature } from '../src/signature';
import {
  API,
  DASHBOARD,
  NOW_MS,
  REPORT_BODY,
  SECRET,
  TOKEN,
  fakeUpstream,
  ingestRequest,
  limiter,
  makeEnv,
} from './helpers';

const deps = (upstream = fakeUpstream()) => ({ fetch: upstream.fetch, now: () => NOW_MS });

async function problem(response: Response, status: number): Promise<Record<string, unknown>> {
  expect(response.status).toBe(status);
  expect(response.headers.get('content-type')).toMatch(/^application\/problem\+json/);
  const body: Record<string, unknown> = await response.json();
  expect(body.status).toBe(status);
  return body;
}

describe('signature (shared vector with tests/unit/test_models_and_signing.py)', () => {
  it('accepts the cross-language HMAC vector', async () => {
    const result = await verifySignature({
      secret: 's'.repeat(32),
      body: new TextEncoder().encode('{"a":1}'),
      timestamp: '1800000000',
      signature: 'sha256=5900c81bf568d90e7fdb58396bea548309b292217acc7e6df76b53b4032a0471',
      nowS: 1_800_000_000,
      maxAgeS: 300,
    });
    expect(result).toEqual({ ok: true });
  });

  it.each([
    [null, 'sha256=' + '0'.repeat(64), 'missing'],
    ['1800000000', null, 'missing'],
    ['soon', 'sha256=' + '0'.repeat(64), 'timestamp'],
    ['1800000000', 'sha1=abc', 'format'],
    ['1800000000', 'sha256=' + 'z'.repeat(64), 'format'],
    ['1800000000', 'sha256=' + '0'.repeat(64), 'mismatch'],
  ])('rejects timestamp=%s signature=%s (%s)', async (timestamp, signature, reason) => {
    const result = await verifySignature({
      secret: SECRET,
      body: new Uint8Array(),
      timestamp,
      signature,
      nowS: 1_800_000_000,
      maxAgeS: 300,
    });
    expect(result).toEqual({ ok: false, reason });
  });
});

describe('ingest', () => {
  // UNIT-W1
  it('forwards a valid report unchanged with the forward token', async () => {
    const upstream = fakeUpstream();
    const response = await handle(await ingestRequest(REPORT_BODY), makeEnv(), deps(upstream));
    expect(response.status).toBe(201);
    expect(upstream.requests).toHaveLength(1);
    const [forwarded] = upstream.requests;
    expect(forwarded?.url).toBe(`${API}/v1/reports`);
    expect(forwarded?.method).toBe('POST');
    expect(forwarded?.headers.get('X-Gatekeeper-Forward-Token')).toBe(TOKEN);
    expect(forwarded?.headers.get('X-Gatekeeper-Signature')).toMatch(/^sha256=/);
    expect(forwarded?.headers.get('X-Gatekeeper-Timestamp')).toBe(String(NOW_MS / 1000));
    expect(forwarded?.headers.get('X-Request-Id')).toBe('8f00aa-AMS');
    expect(await forwarded?.text()).toBe(REPORT_BODY);
  });

  // SEC-W1
  it('rejects a missing signature without forwarding', async () => {
    const upstream = fakeUpstream();
    const request = new Request('https://worker.example.test/v1/reports', {
      method: 'POST',
      body: REPORT_BODY,
    });
    await problem(await handle(request, makeEnv(), deps(upstream)), 401);
    expect(upstream.requests).toHaveLength(0);
  });

  it('rejects a signature made with another secret', async () => {
    const upstream = fakeUpstream();
    const request = await ingestRequest(REPORT_BODY, { secret: 'x'.repeat(40) });
    await problem(await handle(request, makeEnv(), deps(upstream)), 401);
    expect(upstream.requests).toHaveLength(0);
  });

  // SEC-W2
  it('rejects a tampered body', async () => {
    const signed = await ingestRequest(REPORT_BODY);
    const tampered = new Request(signed, { body: REPORT_BODY.replace('1', '2') });
    await problem(await handle(tampered, makeEnv(), deps()), 401);
  });

  // SEC-W3
  it.each([-301, 301])('rejects a timestamp %i s away from now', async (skew) => {
    const request = await ingestRequest(REPORT_BODY, { timestamp: NOW_MS / 1000 + skew });
    await problem(await handle(request, makeEnv(), deps()), 401);
  });

  // SEC-W4
  it('rejects a body larger than MAX_BODY_BYTES', async () => {
    const body = 'x'.repeat(2048);
    const request = await ingestRequest(body);
    await problem(await handle(request, makeEnv({ MAX_BODY_BYTES: '1024' }), deps()), 413);
  });

  it('rejects a lying Content-Length', async () => {
    const body = 'x'.repeat(2048);
    const request = await ingestRequest(body, { headers: { 'Content-Length': '10' } });
    await problem(await handle(request, makeEnv({ MAX_BODY_BYTES: '1024' }), deps()), 413);
  });

  // SEC-W5
  it('returns 429 when the ingest limiter refuses', async () => {
    const ingestLimiter = limiter(false);
    const upstream = fakeUpstream();
    const response = await handle(
      await ingestRequest(REPORT_BODY),
      makeEnv({ INGEST_LIMITER: ingestLimiter }),
      deps(upstream),
    );
    await problem(response, 429);
    expect(response.headers.get('Retry-After')).toBe('60');
    expect(ingestLimiter.keys).toEqual(['ingest:203.0.113.7']);
    expect(upstream.requests).toHaveLength(0);
  });

  // SEC-W7
  it('does not pass a client-supplied forward token through', async () => {
    const upstream = fakeUpstream();
    const request = await ingestRequest(REPORT_BODY, {
      headers: { 'X-Gatekeeper-Forward-Token': 'attacker', Cookie: 'a=b', Authorization: 'Bearer x' },
    });
    await handle(request, makeEnv(), deps(upstream));
    const [forwarded] = upstream.requests;
    expect(forwarded?.headers.get('X-Gatekeeper-Forward-Token')).toBe(TOKEN);
    expect(forwarded?.headers.get('Cookie')).toBeNull();
    expect(forwarded?.headers.get('Authorization')).toBeNull();
  });
});

describe('reads', () => {
  // UNIT-W2
  it.each([
    '/v1/changes?limit=5&cursor=abc',
    `/v1/changes/I${'a'.repeat(40)}/builds?limit=3`,
    '/v1/flaky-tests',
  ])('forwards GET %s with query and CORS for the dashboard', async (path) => {
    const upstream = fakeUpstream(() => Response.json({ items: [] }));
    const request = new Request(`https://worker.example.test${path}`, {
      headers: { Origin: DASHBOARD, 'CF-Connecting-IP': '198.51.100.1' },
    });
    const response = await handle(request, makeEnv(), deps(upstream));
    expect(response.status).toBe(200);
    expect(upstream.requests[0]?.url).toBe(`${API}${path}`);
    expect(upstream.requests[0]?.headers.get('X-Gatekeeper-Forward-Token')).toBe(TOKEN);
    expect(response.headers.get('Access-Control-Allow-Origin')).toBe(DASHBOARD);
    expect(response.headers.get('Vary')).toContain('Origin');
  });

  it('rate limits reads per IP', async () => {
    const readLimiter = limiter(false);
    const request = new Request('https://worker.example.test/v1/flaky-tests', {
      headers: { 'CF-Connecting-IP': '198.51.100.1' },
    });
    await problem(await handle(request, makeEnv({ READ_LIMITER: readLimiter }), deps()), 429);
    expect(readLimiter.keys).toEqual(['read:198.51.100.1']);
  });

  it.each(['/', '/healthz', '/v1/diagnostics/sentry-error', '/v1/changes/Ibad/builds'])(
    'returns 404 for %s',
    async (path) => {
      const upstream = fakeUpstream();
      await problem(
        await handle(new Request(`https://worker.example.test${path}`), makeEnv(), deps(upstream)),
        404,
      );
      expect(upstream.requests).toHaveLength(0);
    },
  );

  it('routes dot segments only after URL normalisation', async () => {
    const upstream = fakeUpstream();
    const response = await handle(
      new Request('https://worker.example.test/v1/changes/../reports'),
      makeEnv(),
      deps(upstream),
    );
    await problem(response, 405); // normalised to GET /v1/reports
    expect(upstream.requests).toHaveLength(0);
  });

  it.each([
    ['DELETE', '/v1/changes'],
    ['GET', '/v1/reports'],
    ['POST', '/v1/flaky-tests'],
  ])('returns 405 for %s %s', async (method, path) => {
    const response = await handle(
      new Request(`https://worker.example.test${path}`, { method }),
      makeEnv(),
      deps(),
    );
    await problem(response, 405);
    expect(response.headers.get('Allow')).toBeTruthy();
  });
});

describe('CORS', () => {
  // SEC-W6
  it('answers preflight for the dashboard origin with GET only', async () => {
    const request = new Request('https://worker.example.test/v1/changes', {
      method: 'OPTIONS',
      headers: { Origin: DASHBOARD, 'Access-Control-Request-Method': 'GET' },
    });
    const response = await handle(request, makeEnv(), deps());
    expect(response.status).toBe(204);
    expect(response.headers.get('Access-Control-Allow-Origin')).toBe(DASHBOARD);
    expect(response.headers.get('Access-Control-Allow-Methods')).toBe('GET');
    expect(response.headers.get('Access-Control-Allow-Credentials')).toBeNull();
  });

  it('gives no CORS headers to other origins', async () => {
    const upstream = fakeUpstream(() => Response.json({ items: [] }));
    const request = new Request('https://worker.example.test/v1/changes', {
      headers: { Origin: 'https://evil.example' },
    });
    const response = await handle(request, makeEnv(), deps(upstream));
    expect(response.headers.get('Access-Control-Allow-Origin')).toBeNull();
    const preflight = await handle(
      new Request('https://worker.example.test/v1/changes', {
        method: 'OPTIONS',
        headers: { Origin: 'https://evil.example' },
      }),
      makeEnv(),
      deps(),
    );
    expect(preflight.status).toBe(403);
  });

  it('never allows CORS on ingest', async () => {
    const response = await handle(
      await ingestRequest(REPORT_BODY, { headers: { Origin: DASHBOARD } }),
      makeEnv(),
      deps(),
    );
    expect(response.headers.get('Access-Control-Allow-Origin')).toBeNull();
  });
});

describe('configuration and upstream failures', () => {
  // UNIT-W3
  it.each([
    { REPORT_HMAC_SECRET: 'short' },
    { WORKER_FORWARD_TOKEN: undefined },
    { API_ORIGIN: 'http://api.example.test' },
    { API_ORIGIN: 'https://replace-me-api.invalid' },
    { DASHBOARD_ORIGIN: 'not a url' },
    { MAX_BODY_BYTES: 'lots' },
  ])('fails closed with 500 for invalid env %o', async (override) => {
    const upstream = fakeUpstream();
    const response = await handle(await ingestRequest(REPORT_BODY), makeEnv(override), deps(upstream));
    const body = await problem(response, 500);
    expect(JSON.stringify(body)).not.toContain(SECRET);
    expect(upstream.requests).toHaveLength(0);
  });

  // UNIT-W4
  it('returns 502 when the API is unreachable', async () => {
    const failing = {
      fetch: () => Promise.reject(new Error('connect ECONNREFUSED 10.0.0.1')),
      now: () => NOW_MS,
    };
    const response = await handle(await ingestRequest(REPORT_BODY), makeEnv(), failing);
    const body = await problem(response, 502);
    expect(JSON.stringify(body)).not.toContain('10.0.0.1');
  });

  it('passes API problem responses through unchanged', async () => {
    const upstream = fakeUpstream(
      () =>
        new Response(JSON.stringify({ status: 422, title: 'Unprocessable' }), {
          status: 422,
          headers: { 'Content-Type': 'application/problem+json' },
        }),
    );
    const response = await handle(await ingestRequest(REPORT_BODY), makeEnv(), deps(upstream));
    expect(response.status).toBe(422);
  });
});

describe('runtime entry point', () => {
  it('uses the global fetch and clock', async () => {
    const { default: worker } = await import('../src/index');
    const upstream = vi.fn(() => Promise.resolve(Response.json({ items: [] })));
    vi.stubGlobal('fetch', upstream);
    try {
      // The runtime hands the Worker an incoming request (with Cloudflare cf properties); tests build a plain one.
      // tsc (exactOptionalPropertyTypes) needs this cast; the lint rule's looser comparison calls it redundant.
      // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-assertion
      const request = new Request('https://worker.example.test/v1/flaky-tests') as Parameters<
        typeof worker.fetch
      >[0];
      const response = await worker.fetch(request, makeEnv());
      expect(response.status).toBe(200);
      expect(upstream).toHaveBeenCalledOnce();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('treats a POST without body as an empty, unsigned report', async () => {
    const upstream = fakeUpstream();
    const request = new Request('https://worker.example.test/v1/reports', { method: 'POST' });
    await problem(await handle(request, makeEnv(), deps(upstream)), 401);
    expect(upstream.requests).toHaveLength(0);
  });
});
