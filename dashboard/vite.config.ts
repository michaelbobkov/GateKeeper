import react from '@vitejs/plugin-react';
import { loadEnv, type Plugin } from 'vite';
import { defineConfig } from 'vitest/config';

import { parseConfig } from './src/config';
import { connectSrcMeta } from './src/csp';

/** Injects a CSP <meta> limiting connect-src to VITE_API_BASE_URL (production builds only). */
function cspConnectSrc(mode: string): Plugin {
  return {
    name: 'gatekeeper-csp-connect-src',
    apply: 'build',
    transformIndexHtml(html) {
      const { apiBaseUrl } = parseConfig(loadEnv(mode, process.cwd(), 'VITE_'));
      return html.replace(
        '</title>',
        `</title>
    ${connectSrcMeta(apiBaseUrl)}`,
      );
    },
  };
}

export default defineConfig(({ mode }) => ({
  plugins: [react(), cspConnectSrc(mode)],
  build: {
    manifest: true,
    // TrendChart is lazy-loaded (off the first-load path); the initial-JS budget is enforced by scripts/check-bundle-size.mjs
    chunkSizeWarningLimit: 700,
    sourcemap: false,
    target: 'es2022',
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./test/setup.ts'],
    include: ['test/**/*.test.{ts,tsx}'],
    css: false,
    server: { deps: { inline: [/@gravity-ui/] } },
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/main.tsx', 'src/components/TrendChart.tsx', 'src/vite-env.d.ts'],
      thresholds: { lines: 85, branches: 80, functions: 85, statements: 85 },
    },
  },
}));
