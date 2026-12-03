// GateKeeper edge Worker: the single public entry point (spec: docs/spec/services/worker.md).
// Ingest: rate limit -> size limit -> HMAC check -> forward. Reads: rate limit -> CORS -> forward.
import { type Config, type Env, parseEnv } from './config';
import { problem } from './problem';
import { verifySignature } from './signature';

export interface Deps {
  fetch: (request: Request) => Promise<Response>;
  now: () => number;
}

type Route = { kind: 'ingest' } | { kind: 'read' };

const CHANGE_ID = 'I[0-9a-f]{40}';
const READ_PATHS = [
  /^\/v1\/changes$/,
  new RegExp(`^/v1/changes/${CHANGE_ID}/builds$`),
  /^\/v1\/flaky-tests$/,
];
const FORWARDED_HEADERS = ['Content-Type', 'X-Gatekeeper-Timestamp', 'X-Gatekeeper-Signature'];
const UPSTREAM_TIMEOUT_MS = 15_000;

function route(pathname: string): Route | null {
  if (pathname === '/v1/reports') {
    return { kind: 'ingest' };
  }
  return READ_PATHS.some((pattern) => pattern.test(pathname)) ? { kind: 'read' } : null;
}

function log(event: string, fields: Record<string, unknown>): void {
  console.log(JSON.stringify({ event, ...fields }));
}

function corsHeaders(request: Request, config: Config): Record<string, string> {
  const origin = request.headers.get('Origin');
  return origin === config.DASHBOARD_ORIGIN
    ? { 'Access-Control-Allow-Origin': origin, Vary: 'Origin', 'Access-Control-Max-Age': '600' }
    : { Vary: 'Origin' };
}

async function readBounded(request: Request, maxBytes: number): Promise<Uint8Array | null> {
  const declared = Number(request.headers.get('Content-Length') ?? '0');
  if (declared > maxBytes) {
    return null;
  }
  if (!request.body) {
    return new Uint8Array();
  }
  const reader = request.body.getReader() as ReadableStreamDefaultReader<Uint8Array>;
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    size += value.byteLength;
    if (size > maxBytes) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  const body = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return body;
}

async function forward(
  request: Request,
  config: Config,
  deps: Deps,
  traceId: string,
  body: Uint8Array | null,
): Promise<Response> {
  const url = new URL(request.url);
  // Headers are rebuilt from an allow-list: client cookies, auth headers or a fake forward token never pass.
  const headers = new Headers({
    'X-Gatekeeper-Forward-Token': config.WORKER_FORWARD_TOKEN,
    'X-Request-Id': traceId,
  });
  for (const name of FORWARDED_HEADERS) {
    const value = request.headers.get(name);
    if (value !== null) {
      headers.set(name, value);
    }
  }
  const clientIp = request.headers.get('CF-Connecting-IP');
  if (clientIp) {
    headers.set('CF-Connecting-IP', clientIp);
  }
  const upstream = new Request(`${config.API_ORIGIN}${url.pathname}${url.search}`, {
    method: request.method,
    headers,
    ...(body ? { body } : {}),
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
  });
  const started = deps.now();
  try {
    const response = await deps.fetch(upstream);
    log('forwarded', { path: url.pathname, status: response.status, ms: deps.now() - started });
    return response;
  } catch {
    log('upstream_error', { path: url.pathname });
    return problem(502, 'bad-gateway', traceId, { detail: 'The API could not be reached.' });
  }
}

async function handleIngest(request: Request, config: Config, deps: Deps, traceId: string, ip: string) {
  const { success } = await config.INGEST_LIMITER.limit({ key: `ingest:${ip}` });
  if (!success) {
    log('rate_limited', { route: 'ingest', ip });
    return problem(429, 'rate-limited', traceId, { headers: { 'Retry-After': '60' } });
  }
  const body = await readBounded(request, config.MAX_BODY_BYTES);
  if (body === null) {
    log('rejected', { reason: 'too_large', ip });
    return problem(413, 'payload-too-large', traceId);
  }
  const verdict = await verifySignature({
    secret: config.REPORT_HMAC_SECRET,
    body,
    timestamp: request.headers.get('X-Gatekeeper-Timestamp'),
    signature: request.headers.get('X-Gatekeeper-Signature'),
    nowS: Math.floor(deps.now() / 1000),
    maxAgeS: config.SIGNATURE_MAX_AGE_S,
  });
  if (!verdict.ok) {
    log('rejected', { reason: `signature_${verdict.reason}`, ip });
    return problem(401, 'unauthorized', traceId, { detail: 'Missing or invalid signature.' });
  }
  return forward(request, config, deps, traceId, body);
}

async function handleRead(request: Request, config: Config, deps: Deps, traceId: string, ip: string) {
  const cors = corsHeaders(request, config);
  const { success } = await config.READ_LIMITER.limit({ key: `read:${ip}` });
  const response = success
    ? await forward(request, config, deps, traceId, null)
    : problem(429, 'rate-limited', traceId, { headers: { 'Retry-After': '60' } });
  const withCors = new Response(response.body, response);
  for (const [name, value] of Object.entries(cors)) {
    withCors.headers.set(name, value);
  }
  return withCors;
}

function preflight(request: Request, config: Config, traceId: string): Response {
  if (request.headers.get('Origin') !== config.DASHBOARD_ORIGIN) {
    return problem(403, 'cors-forbidden', traceId);
  }
  return new Response(null, {
    status: 204,
    headers: { ...corsHeaders(request, config), 'Access-Control-Allow-Methods': 'GET' },
  });
}

export async function handle(request: Request, env: Env, deps: Deps): Promise<Response> {
  const traceId = request.headers.get('cf-ray') ?? crypto.randomUUID();
  const parsed = parseEnv(env);
  if (!parsed.ok) {
    log('config_invalid', { keys: parsed.invalidKeys });
    return problem(500, 'internal-error', traceId);
  }
  const { config } = parsed;
  const url = new URL(request.url);
  const matched = route(url.pathname);
  if (!matched) {
    return problem(404, 'not-found', traceId);
  }
  const ip = request.headers.get('CF-Connecting-IP') ?? 'unknown';
  if (matched.kind === 'ingest') {
    return request.method === 'POST'
      ? handleIngest(request, config, deps, traceId, ip)
      : problem(405, 'method-not-allowed', traceId, { headers: { Allow: 'POST' } });
  }
  if (request.method === 'OPTIONS') {
    return preflight(request, config, traceId);
  }
  return request.method === 'GET'
    ? handleRead(request, config, deps, traceId, ip)
    : problem(405, 'method-not-allowed', traceId, { headers: { Allow: 'GET, OPTIONS' } });
}

export default {
  fetch(request, env) {
    return handle(request, env, { fetch: (upstream) => fetch(upstream), now: () => Date.now() });
  },
} satisfies ExportedHandler<Env>;
