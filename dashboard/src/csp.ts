// Build-time only: narrows the CSP that vercel.json sends (which cannot know the Worker origin) to the
// exact API origin. Browsers enforce every CSP they receive, so the effective connect-src is this one.
export function connectSrcMeta(apiBaseUrl: string): string {
  const url = new URL(apiBaseUrl);
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && url.hostname === 'localhost')) {
    throw new Error('API origin must use https (http only for localhost)');
  }
  return `<meta http-equiv="Content-Security-Policy" content="connect-src 'self' ${url.origin}" />`;
}
