import type { Env } from '../src/config';

export const SECRET = 'w'.repeat(40);
export const TOKEN = 't'.repeat(40);
export const API = 'https://api.example.test';
export const DASHBOARD = 'https://dash.example.test';
export const NOW_MS = 1_800_000_000_000;

export interface Upstream {
  requests: Request[];
  fetch: (input: Request) => Promise<Response>;
}

export function fakeUpstream(
  response: () => Response = () => Response.json({ ok: true }, { status: 201 }),
): Upstream {
  const requests: Request[] = [];
  return {
    requests,
    fetch: (input: Request) => {
      requests.push(input);
      return Promise.resolve(response());
    },
  };
}

export function limiter(success = true): RateLimit & { keys: string[] } {
  const keys: string[] = [];
  return {
    keys,
    limit: (options: { key: string }) => {
      keys.push(options.key);
      return Promise.resolve({ success });
    },
  };
}

export function makeEnv(overrides: Partial<Record<keyof Env, unknown>> = {}): Env {
  return {
    API_ORIGIN: API,
    DASHBOARD_ORIGIN: DASHBOARD,
    SIGNATURE_MAX_AGE_S: '300',
    MAX_BODY_BYTES: '1048576',
    REPORT_HMAC_SECRET: SECRET,
    WORKER_FORWARD_TOKEN: TOKEN,
    INGEST_LIMITER: limiter(),
    READ_LIMITER: limiter(),
    ...overrides,
  } as Env;
}

function toHex(buffer: ArrayBuffer): string {
  return [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

export async function signatureFor(secret: string, timestamp: number, body: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    'raw',
    new TextEncoder().encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  const mac = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(`${String(timestamp)}.${body}`));
  return `sha256=${toHex(mac)}`;
}

export async function ingestRequest(
  body: string,
  opts: { secret?: string; timestamp?: number; headers?: Record<string, string> } = {},
): Promise<Request> {
  const timestamp = opts.timestamp ?? NOW_MS / 1000;
  return new Request('https://worker.example.test/v1/reports', {
    method: 'POST',
    body,
    headers: {
      'Content-Type': 'application/json',
      'CF-Connecting-IP': '203.0.113.7',
      'cf-ray': '8f00aa-AMS',
      'X-Gatekeeper-Timestamp': String(timestamp),
      'X-Gatekeeper-Signature': await signatureFor(opts.secret ?? SECRET, timestamp, body),
      ...opts.headers,
    },
  });
}

export const REPORT_BODY = JSON.stringify({ schema_version: 1, build: {}, tests: [] });
