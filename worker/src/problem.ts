// RFC 9457 problem details, same shape as the API's.

const STATUS_TITLES: Record<number, string> = {
  401: 'Unauthorized',
  403: 'Forbidden',
  404: 'Not Found',
  405: 'Method Not Allowed',
  413: 'Content Too Large',
  429: 'Too Many Requests',
  500: 'Internal Server Error',
  502: 'Bad Gateway',
};

export function problem(
  status: number,
  slug: string,
  traceId: string,
  options: { detail?: string; headers?: Record<string, string> } = {},
): Response {
  const body = {
    type: `urn:gatekeeper:problem:${slug}`,
    title: STATUS_TITLES[status] ?? 'Error',
    status,
    ...(options.detail ? { detail: options.detail } : {}),
    trace_id: traceId,
  };
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/problem+json', 'Cache-Control': 'no-store', ...options.headers },
  });
}
