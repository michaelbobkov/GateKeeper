// The only place the dashboard reads its (build-time, public) environment. Fails fast on bad values.
import { z } from 'zod';

const configSchema = z.object({
  VITE_API_BASE_URL: z
    .string({ error: 'VITE_API_BASE_URL is required' })
    .pipe(z.url('VITE_API_BASE_URL must be a URL'))
    .refine((value) => {
      const url = URL.parse(value);
      return url?.protocol === 'https:' || (url?.protocol === 'http:' && url.hostname === 'localhost');
    }, 'VITE_API_BASE_URL must use https (http only for localhost)')
    .transform((value) => value.replace(/\/+$/, '')),
});

export interface AppConfig {
  apiBaseUrl: string;
}

export function parseConfig(env: Record<string, unknown>): AppConfig {
  const result = configSchema.safeParse(env);
  if (!result.success) {
    const reasons = result.error.issues.map((issue) => issue.message).join('; ');
    throw new Error(`Invalid dashboard configuration (VITE_API_BASE_URL): ${reasons}`);
  }
  return { apiBaseUrl: result.data.VITE_API_BASE_URL };
}
