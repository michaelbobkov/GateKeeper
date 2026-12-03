import { describe, expect, it } from 'vitest';

import { connectSrcMeta } from '../src/csp';

describe('build-time CSP', () => {
  // SEC-UI1: the browser may only call the configured Worker origin
  it('limits connect-src to the API origin', () => {
    const meta = connectSrcMeta('https://worker.example.test/some/path');
    expect(meta).toBe(
      `<meta http-equiv="Content-Security-Policy" content="connect-src 'self' https://worker.example.test" />`,
    );
  });

  it('rejects anything that is not a plain https origin', () => {
    expect(() => connectSrcMeta('https://worker.example.test" onload="x')).toThrow();
    expect(() => connectSrcMeta('javascript:alert(1)')).toThrow();
  });
});
